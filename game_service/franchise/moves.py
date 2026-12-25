"""Everything a franchise can do on its own, by name.

A move takes a :class:`Desk` (whose franchise, in which world, today) and its
parameters, does the thing through the same service a promoter's own click
goes through, and returns one line saying what happened. Every check those
services make still applies: league rules, budgets, divisions, cooldowns.

The queue (``orders``) and the autopilot's own decisions both act through
:func:`run`, so a planned signing and a decided one are the same signing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional

from sqlalchemy.orm import Session

from game_service.franchise import guidance as guidance_service
from game_service.franchise.ledger import after
from models.franchise_models import FranchiseGuidanceDB
from models.game_models import (
    BackstageIncidentDB, ChampionshipDB, ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB,
    PlayerActionDB, PlayerDB, PromoterDealDB, SchoolDB, TraineeDB, WorldDB, WrestlerIntentDB,
)

# A free agent the autopilot signs gets a year, so a roster can turn over.
NEW_DEAL_DAYS = 364
# What the Free Agents screen offers anyone. The autopilot pays what its owner's own click would.
SIGNING_PAY = 2000.0


class MoveError(ValueError):
    """A move that can't be made now; the message says why."""


@dataclass
class Desk:
    """One promotion's desk, today."""
    db: Session
    world: WorldDB
    fed: GameFederationDB
    row: FranchiseGuidanceDB
    log_event: Callable
    player: Optional[PlayerDB] = None

    @property
    def today(self) -> str:
        return self.world.current_game_date

    @property
    def guidance(self) -> Dict[str, Any]:
        return guidance_service.merged(self.row.guidance)

    @property
    def memory(self) -> Dict[str, Any]:
        return self.row.memory or {}


def desk(db: Session, world: WorldDB, fed: GameFederationDB, log_event: Optional[Callable] = None) -> Desk:
    player = db.query(PlayerDB).filter(
        PlayerDB.world_id == world.id, PlayerDB.federation_id == fed.id, PlayerDB.is_active.is_(True)).first()
    return Desk(db, world, fed, guidance_service.get_or_create(db, fed), log_event or _writer(db, world), player)


def _writer(db: Session, world: WorldDB) -> Callable:
    """Writes to the world's own log, for a move an owner makes between days."""
    from models.game_models import GameNarrativeLogDB

    def log(event_type: str, description: str, involved: Optional[list] = None, importance: int = 5) -> None:
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick or 0,
            event_type=event_type, description=description, involved_entities=involved or [], importance=importance))
    return log


def _wrestler(d: Desk, wrestler_id: Any) -> GameWrestlerDB:
    found = d.db.get(GameWrestlerDB, wrestler_id) if isinstance(wrestler_id, str) else None
    if found is None or found.world_id != d.world.id:
        raise MoveError("That wrestler isn't in this world.")
    return found


def contract_of(d: Desk, wrestler_id: str) -> Optional[ContractDB]:
    return d.db.query(ContractDB).filter(
        ContractDB.world_id == d.world.id, ContractDB.federation_id == d.fed.id,
        ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active").first()


def _on_roster(d: Desk, wrestler_id: Any) -> GameWrestlerDB:
    found = _wrestler(d, wrestler_id)
    if contract_of(d, found.id) is None:
        raise MoveError(f"{found.name} isn't on your roster.")
    return found


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


# -- people ------------------------------------------------------------------

def sign(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service.player_action_handler import PlayerActionHandler, get_active_contract

    wrestler = _wrestler(d, p.get("wrestler_id"))
    if not wrestler.is_active:
        raise MoveError(f"{wrestler.name} isn't wrestling.")
    if get_active_contract(d.db, wrestler.id) is not None:
        raise MoveError(f"{wrestler.name} is under contract.")
    salary = float(p.get("salary") or SIGNING_PAY)
    handler = PlayerActionHandler(d.db, d.world, d.log_event)
    result = handler.execute(PlayerActionDB(
        world_id=d.world.id, player_id=d.player.id if d.player else None, action_type="sign_wrestler",
        action_data={"wrestler_id": wrestler.id, "federation_id": d.fed.id, "salary_weekly": salary}))
    contract = d.db.get(ContractDB, result["contract_id"])
    contract.end_date = after(d.today, int(p.get("days") or NEW_DEAL_DAYS))
    d.db.flush()
    return f"Signed {wrestler.name} for {_money(salary)} a week."


def buy_out(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import inter_federation_service
    from models.game_schemas import TalentOfferCreate

    wrestler = _wrestler(d, p.get("wrestler_id"))
    kind = p.get("kind") if p.get("kind") in ("buyout", "expiring") else "buyout"
    offer = inter_federation_service.create_promoter_offer(
        d.db, d.world, d.fed.id,
        TalentOfferCreate(wrestler_id=wrestler.id, kind=kind, salary_offered=float(p["salary"])))
    fee = f" and a {_money(offer.buyout_fee)} fee" if getattr(offer, "buyout_fee", None) else ""
    return f"Offered {wrestler.name} {_money(float(p['salary']))} a week{fee} to come over."


def _talks(d: Desk, wrestler_id: Any) -> ContractRenewalDB:
    from game_service import contract_renewal_service as renewals
    wrestler = _on_roster(d, wrestler_id)
    contract = contract_of(d, wrestler.id)
    found = renewals.talks_for(d.db, contract) if contract.end_date else None
    return found or renewals.open_early(d.db, contract, wrestler, d.today)


def renew(d: Desk, p: Mapping[str, Any]) -> str:
    """Offer a new deal: the asked price, or a share of it, for so many weeks."""
    from game_service import contract_renewal_service as renewals
    talks = _talks(d, p.get("wrestler_id"))
    name = _wrestler(d, talks.wrestler_id).name
    weeks = int(p["weeks"]) if p.get("weeks") else None
    if talks.status == "countered" and not p.get("salary") and not p.get("share"):
        renewals.promoter_accept_counter(d.db, talks, d.today, d.log_event)
    else:
        ask = talks.counter_salary if talks.status == "countered" and talks.counter_salary else talks.ask_salary
        salary = float(p.get("salary") or ask * float(p.get("share") or 1.0))
        renewals.promoter_offer(d.db, talks, salary, weeks, d.today, d.log_event)
    if talks.status == "signed":
        return f"{name} signed a new deal. {talks.outcome}"
    if talks.status == "walked":
        return f"{name} walked away from talks."
    return f"Made {name} an offer. {talks.outcome or 'They are thinking about it.'}"


def let_go(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import contract_renewal_service as renewals
    talks = _talks(d, p.get("wrestler_id"))
    renewals.promoter_release(d.db, talks, d.today, d.log_event)
    return f"{_wrestler(d, talks.wrestler_id).name} won't get a new deal and leaves on {talks.deadline}."


def request_words(db: Session, intent: WrestlerIntentDB) -> str:
    from game_service import intent_service
    wrestler = db.get(GameWrestlerDB, intent.wrestler_id)
    return f"{wrestler.name if wrestler else 'a wrestler'}'s {intent_service._label(intent)}"


def answer_request(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import intent_service
    intent = d.db.get(WrestlerIntentDB, p.get("request_id"))
    if intent is None or intent.federation_id != d.fed.id:
        raise MoveError("That request isn't yours to answer.")
    what = request_words(d.db, intent)
    intent_service.resolve_intent(d.db, intent, p.get("answer"), d.today, note=p.get("note") or "Autopilot")
    return f"{'Granted' if p.get('answer') == 'grant' else 'Turned down'}: {what}"


def handle_incident(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import incident_service
    incident = d.db.get(BackstageIncidentDB, p.get("incident_id"))
    if incident is None or incident.federation_id != d.fed.id:
        raise MoveError("That incident isn't yours to handle.")
    incident_service.respond(d.db, incident, p.get("response"), d.today, weeks=int(p.get("weeks") or 2))
    return incident.outcome


def push(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import creative_plan_service
    wrestler = _on_roster(d, p.get("wrestler_id"))
    vision = creative_plan_service.get_vision(d.db, d.fed.id)
    if vision is None:
        raise MoveError("There's no creative plan to push anyone in yet.")
    creative_plan_service.update_vision(d.db, d.fed, vision, {"tiers": {wrestler.id: p.get("tier")}}, d.today)
    return f"{wrestler.name} moves to the {str(p.get('tier')).replace('_', ' ')} level."


def start_feud(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import storyline_service
    a, b = _on_roster(d, p.get("wrestler_id")), _on_roster(d, p.get("rival_id"))
    if a.id == b.id:
        raise MoveError("A feud needs two people.")
    story = storyline_service.create_storyline(d.db, d.world.id, d.fed.id, [a.id, b.id], "feud", game_date=d.today)
    return f"Started a feud between {a.name} and {b.name}: {story.name}."


def change_title(d: Desk, p: Mapping[str, Any]) -> str:
    """Plan who takes a title next. The booking carries it out at the next pay-per-view."""
    title = d.db.get(ChampionshipDB, p.get("championship_id"))
    if title is None or title.federation_id != d.fed.id or not title.is_active:
        raise MoveError("That isn't one of your titles.")
    winner = _on_roster(d, p.get("wrestler_id"))
    from game_service import divisions
    if not divisions.fits_title(winner, title):
        raise MoveError(f"{winner.name} can't hold the {title.name}.")
    if title.current_holder_id == winner.id:
        raise MoveError(f"{winner.name} already holds the {title.name}.")
    plans = {**(d.memory.get("title_plans") or {}), title.id: winner.id}
    guidance_service.remember(d.row, title_plans=plans)
    return f"{winner.name} is set to win the {title.name} at the next pay-per-view."


# -- the school --------------------------------------------------------------

def open_school(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    school_service.open_school(d.db, d.world, d.fed.id, d.log_event)
    return "Opened a wrestling school."


def upgrade_school(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    school = school_service.upgrade(d.db, d.world, d.fed.id)
    return f"The school is now a {school_service.LEVELS[school.level]['label'].lower()}."


def scout(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    region, depth = p.get("region") or "northeast", p.get("depth") or "quick"
    found = school_service.scout(d.db, d.world, d.fed.id, region, depth)
    return f"Scouted {school_service.REGIONS[region]['label']} and found {len(found)} prospects."


def enroll(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    trainee = school_service.enroll(d.db, d.world, d.fed.id, p.get("trainee_id"), d.log_event)
    return f"{_wrestler(d, trainee.wrestler_id).name} joins the school."


def call_up(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    trainee = school_service.call_up(d.db, d.world, d.fed.id, p.get("trainee_id"), d.log_event)
    return f"Called up {_wrestler(d, trainee.wrestler_id).name} from the school."


def set_coach(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import school_service
    school = school_service.set_coach(d.db, d.world, d.fed.id, p.get("wrestler_id"))
    return f"{_wrestler(d, school.coach_id).name} is the school's head coach." if school.coach_id \
        else "The school has no head coach."


# -- the business ------------------------------------------------------------

def set_prices(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import business_office
    office = business_office.set_levers(d.db, d.fed, p.get("tickets"), p.get("production"), p.get("medical"))
    said = [f"tickets {office.ticket_level}" if p.get("tickets") else "",
            f"production {office.production_level}" if p.get("production") else "",
            f"medical staff {office.medical_level}" if p.get("medical") else ""]
    said = [s for s in said if s]
    if not said:
        raise MoveError("Nothing to change.")
    return f"Set {', '.join(said)}."


def tv_talks(d: Desk, p: Mapping[str, Any]) -> str:
    """Open talks with a network and settle them: take the offer, or ask for a share more first."""
    from game_service import business_office
    office = business_office.get_or_create(d.db, d.fed)
    if not (office.tv_talks and office.tv_talks.get("status") == "open"):
        office = business_office.open_talks(d.db, d.world, d.fed)
    ask = float(p.get("ask") or 1.0)
    if ask > 1.0 and office.tv_talks["status"] == "open":
        office = business_office.counter(d.db, d.world, d.fed, round(office.tv_talks["offer"] * ask, -2))
    if office.tv_talks["status"] == "open":
        office = business_office.accept(d.db, d.world, d.fed)
    if office.tv_talks["status"] == "signed":
        return (f"Signed a TV deal with {office.tv_contract['network']} for "
                f"{_money(office.tv_contract['weekly_fee'])} a week.")
    return f"{office.tv_talks['network']} walked away from TV talks."


def answer_sponsor(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import business_office
    office = business_office.answer_sponsor(d.db, d.world, d.fed, p.get("sponsor_id"), p.get("answer"))
    name = next(s["name"] for s in office.sponsors if s["id"] == p.get("sponsor_id"))
    return f"Took {name} on as a sponsor." if p.get("answer") == "accept" else f"Turned {name} down."


def answer_deal(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import promoter_deal_service as deals
    deal = d.db.get(PromoterDealDB, p.get("deal_id"))
    if deal is None or deal.partner_federation_id != d.fed.id:
        raise MoveError("That deal isn't yours to answer.")
    if p.get("answer") == "accept":
        deals.accept(d.db, deal, d.world, d.log_event)
        return f"Agreed to {('a ' + deal.kind) if deal.kind != 'supershow' else 'a joint supershow'}."
    deals.decline(d.db, deal, d.today)
    return f"Turned down {('a ' + deal.kind) if deal.kind != 'supershow' else 'a joint supershow'}."


def set_culture(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import culture_service
    culture_service.set_culture(d.fed, p.get("culture"))
    return f"Set the locker room's culture to {culture_service.effects(d.fed)['label'].lower()}."


def take_challenge(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service import season_service
    season_service.pick_challenge(d.db, d.world, d.fed.id, p.get("challenge"))
    return f"Took on a season challenge: {season_service.CHALLENGES[p['challenge']]['title'].lower()}."


# -- the franchise itself ----------------------------------------------------

def change_guidance(d: Desk, p: Mapping[str, Any]) -> str:
    changes = p.get("guidance")
    if not isinstance(changes, dict) or not changes:
        raise MoveError("Say what to change in the guidance.")
    guidance_service.save(d.db, d.fed, changes=changes)
    return "Changed the guidance: " + ", ".join(k.replace("_", " ") for k in changes) + "."


def set_plan(d: Desk, p: Mapping[str, Any]) -> str:
    from game_service.franchise import plans
    if p.get("plan") not in plans.PLANS:
        raise MoveError("That isn't a plan for a season.")
    guidance_service.remember(d.row, plan={"year": int(d.today[:4]), "key": p["plan"]})
    return f"This year's plan: {plans.PLANS[p['plan']]['label'].lower()}."


def nothing(d: Desk, p: Mapping[str, Any]) -> str:
    return str(p.get("say") or "Left things as they are.")


MOVES: Dict[str, Callable[[Desk, Mapping[str, Any]], str]] = {
    "sign": sign, "buy_out": buy_out, "renew": renew, "let_go": let_go, "answer_request": answer_request,
    "handle_incident": handle_incident, "push": push, "start_feud": start_feud, "change_title": change_title,
    "open_school": open_school, "upgrade_school": upgrade_school, "scout": scout, "enroll": enroll,
    "call_up": call_up, "set_coach": set_coach, "set_prices": set_prices, "tv_talks": tv_talks,
    "answer_sponsor": answer_sponsor, "answer_deal": answer_deal, "set_culture": set_culture,
    "take_challenge": take_challenge, "change_guidance": change_guidance, "set_plan": set_plan, "nothing": nothing,
}

# What an owner can put in the queue, and how the screen names it. The others answer things that come up.
QUEUE_MOVES: Dict[str, Dict[str, Any]] = {
    "sign": {"label": "Sign a wrestler", "needs": ["wrestler_id"], "kind": "signing"},
    "renew": {"label": "Give a new deal", "needs": ["wrestler_id"], "kind": "renewal"},
    "let_go": {"label": "Let a deal run out", "needs": ["wrestler_id"], "kind": "renewal"},
    "push": {"label": "Change a push", "needs": ["wrestler_id", "tier"], "kind": "push"},
    "start_feud": {"label": "Start a feud", "needs": ["wrestler_id", "rival_id"], "kind": "feud"},
    "change_title": {"label": "Plan a title change", "needs": ["championship_id", "wrestler_id"], "kind": "push"},
    "open_school": {"label": "Open a school", "needs": [], "kind": "school"},
    "upgrade_school": {"label": "Upgrade the school", "needs": [], "kind": "school"},
    "scout": {"label": "Send a scout", "needs": ["region"], "kind": "school"},
    "set_prices": {"label": "Set prices and production", "needs": [], "kind": "business"},
    "tv_talks": {"label": "Get a TV deal", "needs": [], "kind": "business"},
    "set_culture": {"label": "Change locker room culture", "needs": ["culture"], "kind": "culture"},
    "set_plan": {"label": "Set the year's plan", "needs": ["plan"], "kind": "season_plan"},
    "change_guidance": {"label": "Change the guidance", "needs": ["guidance"], "kind": "season_plan"},
}


def run(d: Desk, move: str, params: Optional[Mapping[str, Any]] = None) -> str:
    """Make one move, all or nothing. Raises MoveError with the reason when it can't be made."""
    fn = MOVES.get(move)
    if fn is None:
        raise MoveError(f"Unknown move: {move}.")
    try:
        with d.db.begin_nested():
            line = fn(d, params or {})
            d.db.flush()
        return line
    except MoveError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise MoveError(str(exc) or "That can't be done now.") from exc


def school_of(d: Desk) -> Optional[SchoolDB]:
    return d.db.query(SchoolDB).filter(SchoolDB.world_id == d.world.id, SchoolDB.federation_id == d.fed.id).first()


def trainees(d: Desk, status: str) -> List[TraineeDB]:
    return d.db.query(TraineeDB).filter(
        TraineeDB.world_id == d.world.id, TraineeDB.federation_id == d.fed.id, TraineeDB.status == status,
    ).order_by(TraineeDB.id).all()
