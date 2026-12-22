"""Exports: a promotion's roster, results and shows as CSV, and a show's results sheet as text.

The CSVs are the promoter's own books, so only someone who can read the
promotion gets them. The results sheet is the played show written out the way
a newsletter would print it, built from the same data as the show page, which
any signed-in player may open.

Cells that start with =, +, - or @ get a leading apostrophe so a spreadsheet
shows them as text instead of running them as formulas.
"""

from __future__ import annotations

import csv
import io
from typing import Dict, Iterable, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from game_service import show_page_service
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB,
)

MAX_ROWS = 5000

ROSTER_COLUMNS = ["name", "gender", "weight_class", "alignment", "popularity", "morale",
                  "weekly_salary", "contract_ends", "titles", "status"]
RESULTS_COLUMNS = ["date", "show", "match_type", "stipulation", "title", "competitors", "winners",
                   "finish", "rating", "minutes"]
SHOWS_COLUMNS = ["date", "show", "type", "venue", "attendance", "capacity", "rating", "tv_rating",
                 "gate", "ppv_buys"]


class ExportError(ValueError):
    """A request that can't be exported."""


def _safe(value) -> str:
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in "=+-@\t\r":
        return "'" + text
    return text


def to_csv(columns: Sequence[str], rows: Iterable[Dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_safe(row.get(c)) for c in columns])
    return buf.getvalue()


def _check_dates(since: Optional[str], until: Optional[str]) -> None:
    for d in (since, until):
        if d is not None and (len(d) != 10 or d[4] != "-" or d[7] != "-"):
            raise ExportError("Dates look like 2026-06-01.")
    if since and until and since > until:
        raise ExportError("The start date is after the end date.")


async def roster_rows(db: AsyncSession, fed: GameFederationDB) -> List[Dict]:
    contracts = (await db.execute(
        select(ContractDB, GameWrestlerDB)
        .join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
        .where(ContractDB.federation_id == fed.id, ContractDB.status.in_(("active", "loaned")))
    )).all()
    titles: Dict[str, List[str]] = {}
    for t in (await db.scalars(
        select(ChampionshipDB)
        .where(ChampionshipDB.federation_id == fed.id, ChampionshipDB.current_holder_id.isnot(None))
    )).all():
        titles.setdefault(t.current_holder_id, []).append(t.name)
    rows = []
    for c, w in contracts:
        rows.append({
            "name": w.name, "gender": w.gender, "weight_class": w.weight_class, "alignment": w.alignment,
            "popularity": w.popularity, "morale": w.morale,
            "weekly_salary": round(c.salary_weekly or 0), "contract_ends": c.end_date,
            "titles": "; ".join(sorted(titles.get(w.id, []))),
            "status": "on loan" if c.status == "loaned" else ("loaned in" if c.loan_deal_id else "signed"),
        })
    rows.sort(key=lambda r: (-(r["popularity"] or 0), r["name"]))
    return rows


async def results_rows(
    db: AsyncSession, fed: GameFederationDB, since: Optional[str] = None,
    until: Optional[str] = None,
) -> List[Dict]:
    _check_dates(since, until)
    stmt = (
        select(MatchDB, ShowDB)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .where(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True), MatchDB.is_completed.is_(True))
    )
    if since:
        stmt = stmt.where(ShowDB.game_date >= since)
    if until:
        stmt = stmt.where(ShowDB.game_date <= until)
    pairs = (await db.execute(
        stmt.order_by(ShowDB.game_date, ShowDB.id, ShowSegmentDB.position).limit(MAX_ROWS)
    )).all()
    if not pairs:
        return []
    mids = [m.id for m, _s in pairs]
    parts: Dict[str, List[MatchParticipantDB]] = {}
    for p in (await db.scalars(
        select(MatchParticipantDB)
        .where(MatchParticipantDB.match_id.in_(mids), MatchParticipantDB.role == "competitor")
        .order_by(MatchParticipantDB.id)
    )).all():
        parts.setdefault(p.match_id, []).append(p)
    wrestler_ids = {p.wrestler_id for ps in parts.values() for p in ps}
    names = (
        {w_id: w_name for w_id, w_name in (await db.execute(
            select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_(wrestler_ids))
        )).all()}
        if wrestler_ids else {}
    )
    title_ids = {m.championship_id for m, _s in pairs if m.championship_id}
    titles = (
        {t_id: t_name for t_id, t_name in (await db.execute(
            select(ChampionshipDB.id, ChampionshipDB.name).where(ChampionshipDB.id.in_(title_ids))
        )).all()}
        if title_ids else {}
    )
    rows = []
    for m, s in pairs:
        ps = parts.get(m.id, [])
        rows.append({
            "date": s.game_date, "show": s.name, "match_type": m.match_type, "stipulation": m.stipulation,
            "title": titles.get(m.championship_id) if m.is_title_match else None,
            "competitors": "; ".join(names.get(p.wrestler_id, "Unknown") for p in ps),
            "winners": "; ".join(names.get(p.wrestler_id, "Unknown") for p in ps if p.is_winner),
            "finish": m.finish_type,
            "rating": m.match_rating, "minutes": m.duration_minutes,
        })
    return rows


async def shows_rows(
    db: AsyncSession, fed: GameFederationDB, since: Optional[str] = None,
    until: Optional[str] = None,
) -> List[Dict]:
    _check_dates(since, until)
    stmt = select(ShowDB).where(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True))
    if since:
        stmt = stmt.where(ShowDB.game_date >= since)
    if until:
        stmt = stmt.where(ShowDB.game_date <= until)
    shows = (await db.scalars(stmt.order_by(ShowDB.game_date, ShowDB.id).limit(MAX_ROWS))).all()
    return [{
        "date": s.game_date, "show": s.name, "type": s.show_type, "venue": s.venue,
        "attendance": s.attendance, "capacity": s.capacity, "rating": s.overall_rating,
        "tv_rating": s.tv_rating, "gate": round(s.gate_revenue) if s.gate_revenue is not None else None,
        "ppv_buys": s.ppv_buys,
    } for s in shows]


def filename(fed: GameFederationDB, kind: str) -> str:
    base = "".join(ch if ch.isalnum() else "-" for ch in (fed.short_name or fed.name or "promotion").lower())
    base = "-".join(part for part in base.split("-") if part) or "promotion"
    return f"{base}-{kind}.csv"


def _stars(rating) -> str:
    return "" if rating is None else f" ({rating:.2f}★)"


async def results_sheet(db: AsyncSession, show: ShowDB) -> str:
    """The show written out as plain text in card order: winners and ratings once it has been run,
    the card alone before that."""
    page = await show_page_service.show_page(db, show)
    played = page["status"] == "completed"
    lines = [f"{page['name']}", " · ".join(x for x in (page["federation"], page["game_date"], page["venue"]) if x)]
    if not played:
        lines.append("Card so far. Results come once the show has been run."
                     if page["status"] != "canceled" else "This show was canceled.")
    if page["attendance"] is not None:
        lines.append(f"Attendance {page['attendance']:,} of {page['capacity']:,}"
                     + (f", show rated {page['overall_rating']:.2f}★" if page["overall_rating"] is not None else ""))
    lines.append("")
    n = 0
    for row in page["segments"]:
        if row["type"] != "match":
            if row.get("title"):
                lines.append(f"   {row['title']}{_stars(row.get('rating'))}")
            continue
        n += 1
        label = row["title"] or " vs. ".join(row["names"])
        if row.get("championship"):
            label += f" for the {row['championship']}"
        if row.get("stakes"):
            label += f" ({row['stakes']})"
        lines.append(f"{n}. {label}{_stars(row.get('rating'))}")
        if not played:
            continue
        winners = row.get("winners") or []
        result = (" & ".join(winners) + " won") if winners else "No winner"
        if row.get("finish"):
            result += f": {row['finish']}"
        lines.append(f"   {result}")
        if row.get("stakes_result"):
            lines.append(f"   {row['stakes_result']}")
    if page["title_changes"]:
        lines.append("")
        lines.append("New champions: " + "; ".join(
            f"{t['new_champion']} ({t['championship']})" for t in page["title_changes"]))
    if page["star_of_the_night"]:
        star = page["star_of_the_night"]
        lines.append(f"Star of the night: {' & '.join(star['names'])}{_stars(star['rating'])}")
    return "\n".join(lines).rstrip() + "\n"
