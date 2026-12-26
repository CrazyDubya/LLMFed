"""Record chases: news, and a note to the promoter, when someone closes in on a record.

After a player-run promotion's show, everyone who wrestled on it is checked
against the world's record book. A wrestler is chasing a record when they
are within ``CLOSE`` (10%) of it without holding it:

- most wins: their wins are at least 90% of the leader's;
- longest win streak: their active streak is at least 90% of the record;
- longest title reign: their current reign is at least 90% of the longest
  reign in the book and isn't that reign.

Records too small to matter (``MIN_RECORD``) are left alone. Each chase is
announced once: a news item, and an alert to the player who runs the
wrestler's promotion (or plays the wrestler), both keyed to the record's
value so the same chase isn't announced twice.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import notification_service, record_book
from game_service.dates import safe_days_between
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchParticipantDB,
    ShowDB, WorldNewsDB,
)

CLOSE = 0.10
MIN_RECORD = {"wins": 10, "streak": 5, "reign": 60}
LABEL = {"wins": "most wins", "streak": "the longest win streak", "reign": "the longest title reign"}


def _threshold(record: int) -> int:
    return math.ceil(record * (1 - CLOSE))


def chases(db: Session, world_id: str, wrestler_ids: List[str], today: Optional[str]) -> List[Dict]:
    """Who among ``wrestler_ids`` is within 10% of a record they don't hold."""
    if not wrestler_ids:
        return []
    rows = record_book._matches(db, world_id)
    results: Dict[str, List[str]] = {}
    for r in rows:
        results.setdefault(r["wrestler_id"], []).append(r["result"])
    out: List[Dict] = []

    wins = {wid: res.count("win") for wid, res in results.items()}
    if wins:
        leader, top = max(wins.items(), key=lambda kv: (kv[1], kv[0]))
        if top >= MIN_RECORD["wins"]:
            for wid in wrestler_ids:
                if wid != leader and top > wins.get(wid, 0) >= _threshold(top):
                    out.append({"kind": "wins", "wrestler_id": wid, "value": wins[wid], "record": top,
                                "holder_id": leader})

    streaks = {wid: record_book._streaks(res) for wid, res in results.items()}
    if streaks:
        holder, best = max(((wid, s["longest_win"]) for wid, s in streaks.items()), key=lambda kv: (kv[1], kv[0]))
        if best >= MIN_RECORD["streak"]:
            for wid in wrestler_ids:
                active = streaks.get(wid, {}).get("active_win", 0)
                if best > active >= _threshold(best):
                    out.append({"kind": "streak", "wrestler_id": wid, "value": active, "record": best,
                                "holder_id": holder})

    reigns = (db.query(ChampionshipHistoryDB, ChampionshipDB)
              .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
              .filter(ChampionshipDB.world_id == world_id).all())
    measured = [(reign, title, safe_days_between(reign.reign_start, reign.reign_end or today)) for reign, title in reigns]
    measured = [m for m in measured if m[2] is not None]
    if measured:
        top_reign, _title, top_days = max(measured, key=lambda m: (m[2], m[0].id))
        if top_days >= MIN_RECORD["reign"]:
            for reign, title, days in measured:
                if (reign.reign_end is None and reign.id != top_reign.id and reign.wrestler_id in wrestler_ids
                        and top_days > days >= _threshold(top_days)):
                    out.append({"kind": "reign", "wrestler_id": reign.wrestler_id, "value": days,
                                "record": top_days, "holder_id": top_reign.wrestler_id, "title": title.name})
    return out


def _sentence(c: Dict, name: str, holder: str) -> tuple:
    if c["kind"] == "wins":
        head = f"RECORD WATCH: {name} closes in on the wins record ({c['record']})"
        body = f"{name} has {c['value']} wins. {holder} holds the record with {c['record']}."
    elif c["kind"] == "streak":
        head = f"RECORD WATCH: {name}'s win streak closes in on the record ({c['record']})"
        body = f"{name} has won {c['value']} in a row. The longest streak is {c['record']}, by {holder}."
    else:
        head = f"RECORD WATCH: {name}'s {c['title']} reign closes in on the record ({c['record']} days)"
        body = (f"{name} has held the {c['title']} for {c['value']} days. "
                f"The longest reign is {c['record']} days, by {holder}.")
    return head, body


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], segments) -> List[str]:
    if fed is None or fed.is_npc is not False:
        return []
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    if not match_ids:
        return []
    ids = sorted({wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id.in_(match_ids), MatchParticipantDB.role.notin_(record_book.NOT_WRESTLING))})
    found = chases(db, show.world_id, ids, show.game_date)
    if not found:
        return []
    people = {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_({c["wrestler_id"] for c in found} | {c["holder_id"] for c in found}))}
    lines = []
    for c in found:
        name, holder = people.get(c["wrestler_id"], "A wrestler"), people.get(c["holder_id"], "someone")
        head, body = _sentence(c, name, holder)
        key = f"record:{c['kind']}:{c['wrestler_id']}:{c['record']}"
        if db.query(WorldNewsDB.id).filter(WorldNewsDB.world_id == show.world_id,
                                           WorldNewsDB.category == "record",
                                           WorldNewsDB.headline == head[:200]).first():
            continue
        db.add(WorldNewsDB(world_id=show.world_id, headline=head[:200], body=body, category="record",
                           game_date=show.game_date, is_kayfabe=True, source="Record Watch",
                           related_entities=[c["wrestler_id"]]))
        feds = [f for (f,) in db.query(ContractDB.federation_id).filter(
            ContractDB.wrestler_id == c["wrestler_id"], ContractDB.status == "active")]
        notification_service.notify_players(
            db, show.world_id, "record", head.replace("RECORD WATCH: ", ""), body, federation_ids=feds,
            wrestler_ids=[c["wrestler_id"]], link=f"/wrestlers/{c['wrestler_id']}", key=key)
        lines.append(head.replace("RECORD WATCH: ", "") + ".")
    db.flush()
    return lines
