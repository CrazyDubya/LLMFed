"""League rules for a shared world: a salary cap, roster limits, a trade deadline and a host veto.

They bind the player-run promotions in a multiplayer world, so a league stays a
contest of booking rather than of who spends most. AI promotions and solo worlds
are left alone.

- **Salary cap:** no signing, raise, renewal, trade or loan may take a
  promotion's weekly payroll over the cap. A promotion already over it (say,
  when the host lowers it) keeps who it has, and can't add more.
- **Roster limits:** no signing or deal may take a roster over the most, and no
  trade, loan or release may take it under the fewest. Contracts that run out
  aren't stopped.
- **Trade deadline:** from the deadline (Nov 1 by default) to the end of the
  year, no trades or loans. They open again on Jan 1.
- **Sealed bids:** a star whose deal runs out can't be signed on the spot. Every
  promotion hands in one secret bid and one night settles it.
- **Rookie draft:** each January the promoters pick from a class of newcomers in
  turn, worst record first.
- **Host veto:** when the host turns it on, a trade or loan between two other
  promoters waits for the host's word once both have said yes. If the host
  says nothing in three days it goes through. The host's own deals don't wait.

The rules live in ``world_config["league_rules"]`` as overrides of the defaults;
only the host changes them. Every signing, deal and release in the league goes
on a log that everyone in the world can read (with no salaries in it).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameFederationDB, GameNarrativeLogDB, PlayerDB, WorldDB

SETTING = "league_rules"
DEFAULTS: Dict[str, Any] = {
    "on": True,
    "salary_cap": 60_000.0,  # weekly payroll
    "roster_min": 4,
    "roster_max": 20,
    "deadline": "11-01",  # month-day; trades and loans close from here to Dec 31
    "host_veto": False,
    "sealed_bids": True,  # a star whose deal runs out goes to a sealed-bid night (sealed_bid_service)
    "rookie_draft": True,  # newcomers are picked in turn each January (rookie_draft_service)
}
MAX_CAP = 10_000_000.0
MAX_ROSTER = 200
HOST_DAYS = 3

# What goes on the league log: signings, deals and releases.
LOG_TYPES = (
    "signing", "talent_signing", "contract_renewed", "wrestler_loaned", "loan_ended", "wrestlers_traded",
    "deal_vetoed", "deal_approved", "wrestler_released",
)


class LeagueRuleError(ValueError):
    """A move the league's rules don't allow."""


# -- the rules ---------------------------------------------------------------------------

def is_shared(world: Optional[WorldDB]) -> bool:
    return bool(world is not None and world.is_multiplayer)


def rules(world: Optional[WorldDB]) -> Dict[str, Any]:
    """The rules in force. Solo worlds have none (``on`` False)."""
    stored = ((world.world_config or {}).get(SETTING) if world is not None else None) or {}
    merged = {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}
    if not is_shared(world):
        merged["on"] = False
    return merged


def _deadline(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        month, day = (int(part) for part in str(value).split("-"))
        date(2024, month, day)  # a leap year, so Feb 29 is allowed
    except (TypeError, ValueError):
        raise LeagueRuleError("The trade deadline is a month and day, like 11-01.") from None
    return f"{month:02d}-{day:02d}"


def configure(world: WorldDB, **changes: Any) -> Dict[str, Any]:
    """Set some of the rules (host only; the caller checks). Returns the rules in force."""
    if not is_shared(world):
        raise LeagueRuleError("League rules are for multiplayer worlds.")
    current = rules(world)
    out = {k: current[k] for k in DEFAULTS}
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise LeagueRuleError(f"Unknown league rule: {key}.")
        if key in ("on", "host_veto", "sealed_bids", "rookie_draft"):
            out[key] = bool(value)
        elif key == "salary_cap":
            if value is None:
                out[key] = None
            else:
                cap = float(value)
                if not 0 < cap <= MAX_CAP:
                    raise LeagueRuleError(f"The salary cap is between $1 and ${MAX_CAP:,.0f} a week, or none.")
                out[key] = cap
        elif key in ("roster_min", "roster_max"):
            count = int(value)
            if not 0 <= count <= MAX_ROSTER:
                raise LeagueRuleError(f"Roster limits are 0 to {MAX_ROSTER}.")
            out[key] = count
        elif key == "deadline":
            out[key] = _deadline(value)
    if out["roster_min"] > out["roster_max"]:
        raise LeagueRuleError("The fewest wrestlers can't be more than the most.")
    world.world_config = {**(world.world_config or {}), SETTING: out}
    return rules(world)


def player_run(db: Session, world_id: str, federation_id: Optional[str]) -> bool:
    """Whether a person runs this promotion (the rules bind only those)."""
    if not federation_id:
        return False
    return db.query(PlayerDB.id).join(GameFederationDB, GameFederationDB.id == PlayerDB.federation_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.federation_id == federation_id,
        PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True),
        GameFederationDB.is_npc.is_(False),
    ).first() is not None


def applies(db: Session, world: Optional[WorldDB], federation_id: Optional[str]) -> bool:
    return bool(world is not None and rules(world)["on"] and player_run(db, world.id, federation_id))


def standing(db: Session, federation_id: str) -> Tuple[int, float]:
    """(wrestlers under contract, weekly payroll). A loaned-out wrestler counts where they are."""
    count, payroll = db.query(func.count(ContractDB.id), func.coalesce(func.sum(ContractDB.salary_weekly), 0.0)).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active",
    ).one()
    return int(count or 0), float(payroll or 0.0)


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def _fed_name(db: Session, federation_id: str) -> str:
    fed = db.get(GameFederationDB, federation_id)
    return (fed.short_name or fed.name) if fed else "That promotion"


def check(db: Session, world: Optional[WorldDB], federation_id: Optional[str], *,
          add_wrestlers: int = 0, add_salary: float = 0.0) -> None:
    """Refuse a move that would break the rules for this promotion. Moves that only help pass."""
    if federation_id is None or not applies(db, world, federation_id):
        return
    r = rules(world)
    count, payroll = standing(db, federation_id)
    name = _fed_name(db, federation_id)
    if add_wrestlers > 0 and r["roster_max"] is not None and count + add_wrestlers > r["roster_max"]:
        raise LeagueRuleError(
            f"League rules: {name} would have {count + add_wrestlers} wrestlers, and the most is {r['roster_max']}.")
    if add_wrestlers < 0 and r["roster_min"] is not None and count + add_wrestlers < r["roster_min"]:
        raise LeagueRuleError(
            f"League rules: {name} would be down to {count + add_wrestlers} wrestlers, and the fewest is "
            f"{r['roster_min']}.")
    if add_salary > 0 and r["salary_cap"] is not None and payroll + add_salary > r["salary_cap"] + 0.005:
        raise LeagueRuleError(
            f"League rules: {name}'s payroll would be {_money(payroll + add_salary)} a week, over the "
            f"{_money(r['salary_cap'])} cap.")


def _month_day(game_date: str) -> Optional[str]:
    return game_date[5:10] if game_date and len(game_date) >= 10 else None


def deadline_passed(world: Optional[WorldDB], game_date: Optional[str] = None) -> bool:
    r = rules(world)
    if not r["on"] or not r["deadline"]:
        return False
    today = _month_day(game_date or (world.current_game_date if world else ""))
    return today is not None and today >= r["deadline"]


def _deadline_words(deadline: str) -> str:
    month, day = (int(part) for part in deadline.split("-"))
    return date(2024, month, day).strftime("%b ") + str(day)


def check_window(world: Optional[WorldDB], game_date: Optional[str] = None) -> None:
    if deadline_passed(world, game_date):
        raise LeagueRuleError(
            f"League rules: the trade deadline ({_deadline_words(rules(world)['deadline'])}) has passed. "
            "Trades and loans open again on Jan 1.")


def check_deal(db: Session, world: WorldDB, kind: str, proposer_id: str, partner_id: str,
               terms: Dict[str, Any]) -> None:
    """A trade or loan, as it would leave both promotions."""
    if kind not in ("loan", "trade") or not rules(world)["on"]:
        return
    if not (player_run(db, world.id, proposer_id) or player_run(db, world.id, partner_id)):
        return
    check_window(world)
    changes: Dict[str, List[float]] = {proposer_id: [0, 0.0], partner_id: [0, 0.0]}
    if kind == "loan":
        salary = float(terms.get("salary_weekly") or 0)
        borrower, lender = str(terms.get("borrower_federation_id")), str(terms.get("lender_federation_id"))
        changes[borrower] = [1, salary]
        changes[lender] = [-1, -salary]
    else:
        salaries = {k: float(v or 0) for k, v in (terms.get("salaries") or {}).items()}
        give, get = terms.get("give_wrestler_ids") or [], terms.get("get_wrestler_ids") or []
        in_ = sum(salaries.get(w, 0.0) for w in get) - sum(salaries.get(w, 0.0) for w in give)
        changes[proposer_id] = [len(get) - len(give), in_]
        changes[partner_id] = [len(give) - len(get), -in_]
    for federation_id, (wrestlers, salary) in changes.items():
        check(db, world, federation_id, add_wrestlers=int(wrestlers), add_salary=salary)


# -- host veto -----------------------------------------------------------------------------

def host_federation_ids(db: Session, world: WorldDB) -> List[str]:
    if not world.host_user_id:
        return []
    return [row[0] for row in db.query(PlayerDB.federation_id).filter(
        PlayerDB.world_id == world.id, PlayerDB.user_id == world.host_user_id,
        PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True), PlayerDB.federation_id.isnot(None),
    )]


def needs_host(db: Session, world: WorldDB, kind: str, federation_ids: Iterable[str]) -> bool:
    """A trade or loan between two other promoters, with the veto on, waits for the host."""
    r = rules(world)
    if not (r["on"] and r["host_veto"] and kind in ("loan", "trade") and world.host_user_id):
        return False
    return not set(federation_ids) & set(host_federation_ids(db, world))


# -- the log and the page -------------------------------------------------------------------

def league_federation_ids(db: Session, world_id: str) -> List[str]:
    return [row[0] for row in db.query(PlayerDB.federation_id).join(
        GameFederationDB, GameFederationDB.id == PlayerDB.federation_id,
    ).filter(
        PlayerDB.world_id == world_id, PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True),
        GameFederationDB.is_npc.is_(False),
    ).distinct()]


def log(db: Session, world: WorldDB, limit: int = 50) -> List[Dict[str, Any]]:
    """Signings, deals and releases that touched a player-run promotion, newest first."""
    feds = set(league_federation_ids(db, world.id))
    if not feds:
        return []
    out: List[Dict[str, Any]] = []
    rows = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world.id, GameNarrativeLogDB.event_type.in_(LOG_TYPES),
    ).order_by(GameNarrativeLogDB.game_date.desc(), GameNarrativeLogDB.tick.desc(),
               GameNarrativeLogDB.id.desc()).limit(limit * 5)
    for row in rows:
        involved = set(row.involved_entities or [])
        if not involved & feds:
            continue
        out.append({"date": row.game_date, "kind": row.event_type, "text": row.description,
                    "federation_ids": sorted(involved & feds)})
        if len(out) >= limit:
            break
    return out


def view(db: Session, world: WorldDB, viewer_federation_id: Optional[str], is_host: bool) -> Dict[str, Any]:
    """The league page: the rules, where each promotion stands, the log, and what waits on the host.

    Payroll is shown only for the viewer's own promotion; rivals show their roster size.
    """
    from game_service import promoter_deal_service as deals
    r = rules(world)
    teams = []
    for federation_id in league_federation_ids(db, world.id):
        count, payroll = standing(db, federation_id)
        mine = federation_id == viewer_federation_id
        teams.append({
            "federation_id": federation_id, "name": _fed_name(db, federation_id), "roster": count, "yours": mine,
            "payroll": round(payroll, 2) if mine else None,
            "cap_room": round(r["salary_cap"] - payroll, 2) if mine and r["salary_cap"] is not None else None,
        })
    teams.sort(key=lambda t: (not t["yours"], t["name"]))
    waiting = []
    if is_host:
        from models.game_models import PromoterDealDB
        for deal in db.query(PromoterDealDB).filter(
            PromoterDealDB.world_id == world.id, PromoterDealDB.status == "awaiting_host",
        ).order_by(PromoterDealDB.decided_on, PromoterDealDB.id):
            waiting.append(deals.host_view(db, deal))
    return {
        "shared": is_shared(world), "rules": r, "is_host": is_host,
        "deadline_passed": deadline_passed(world), "teams": teams, "log": log(db, world),
        "awaiting_host": waiting,
    }
