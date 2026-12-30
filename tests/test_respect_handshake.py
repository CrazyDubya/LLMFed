"""The respect handshake: after a blowoff both gain popularity, and no new feud between them for 60 days."""

from types import SimpleNamespace

import pytest

from game_service import controversy_service, feud_template_service, respect_service as respect
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, StorylineDB,
    StorylineParticipantDB, WorldDB, WorldNewsDB, WrestlerRelationshipDB,
)
from tests.test_stakes import TODAY, _seed, client  # noqa: F401  (client is a pytest fixture)
from tests.test_stakes import db  # noqa: F401  (pytest fixture)


def _blown_off(db, sid="feud", when=TODAY, winner="ace", loser="brute", fed="f"):  # noqa: F811
    db.add(StorylineDB(id=sid, world_id="w", federation_id=fed, name="Ace vs Brute", storyline_type="feud",
                       status="resolved", heat=80, end_date=when,
                       ai_notes={"blowoff": {"winner_id": winner, "loser_id": loser, "date": when}}))
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id=sid, wrestler_id=winner, role="protagonist"),
                StorylineParticipantDB(storyline_id=sid, wrestler_id=loser, role="antagonist")])
    db.flush()
    return db.get(StorylineDB, sid)


def test_handshake_lifts_both_and_starts_a_truce(db):  # noqa: F811
    _seed(db)
    sl = _blown_off(db)
    db.add(WrestlerRelationshipDB(world_id="w", wrestler1_id="ace", wrestler2_id="brute", rivalry_heat=40))
    db.flush()
    assert respect.offer(sl, TODAY)["until"] == "2026-06-15"
    out = respect.shake(db, "f", "feud")
    assert out["until"] == "2026-07-31"
    assert [w["popularity"] for w in out["wrestlers"]] == [53, 53]
    assert db.get(GameWrestlerDB, "brute").morale == 75
    assert db.query(WrestlerRelationshipDB).one().rivalry_heat == 0
    assert db.query(WorldNewsDB).one().headline == "RESPECT: Ace and Brute shake hands"
    assert sl.ai_notes["handshake"] == {"date": TODAY, "until": "2026-07-31"}
    assert respect.offer(sl, TODAY) is None
    with pytest.raises(respect.HandshakeError, match="already shook hands"):
        respect.shake(db, "f", "feud")
    assert respect.at_peace(db, "brute", "ace", "2026-07-31") == "2026-07-31"
    assert respect.at_peace(db, "ace", "brute", "2026-08-01") is None
    assert respect.at_peace(db, "ace", "cole", TODAY) is None


@pytest.mark.parametrize("problem,words", [
    ("late", "last two weeks"), ("other_fed", "isn't at your promotion"), ("left", "still work for"),
    ("unresolved", "last two weeks"),
])
def test_refusals(db, problem, words):  # noqa: F811
    _seed(db)
    sl = _blown_off(db, when="2026-05-01" if problem == "late" else TODAY)
    if problem == "left":
        db.query(ContractDB).filter_by(wrestler_id="brute").update({"status": "released"})
    if problem == "unresolved":
        sl.status = "climax"
    db.flush()
    with pytest.raises(respect.HandshakeError, match=words):
        respect.shake(db, "elsewhere" if problem == "other_fed" else "f", "feud")


def test_no_new_feud_during_the_truce(db):  # noqa: F811
    _seed(db)
    _blown_off(db)
    respect.shake(db, "f", "feud")
    # A template feud is refused.
    with pytest.raises(ValueError, match="no new feud between them until 2026-07-31"):
        feud_template_service.start(db, db.get(WorldDB, "w"), db.get(GameFederationDB, "f"), "revenge", "ace", "brute")
    # A controversial finish brings press, not a rematch.
    db.add(MatchDB(id="m2", world_id="w", match_type="singles", is_completed=True,
                   notes={"controversy": {"winner_id": "ace", "text": "A fast count."}}))
    db.flush()
    db.add_all([MatchParticipantDB(match_id="m2", wrestler_id=w, role="competitor") for w in ("ace", "brute")])
    db.flush()
    controversy_service.on_show(db, db.get(ShowDB, "s"), None, [SimpleNamespace(segment_type="match", match_id="m2")])
    assert db.query(StorylineDB).count() == 1


def test_routes(client):  # noqa: F811
    c, sessions, ids = client
    a, b = ids.wrestlers[:2]
    with sessions.begin() as s:
        show = s.get(ShowDB, ids.show)
        world_id, fed_id = show.world_id, show.federation_id
        s.add(StorylineDB(id="done", world_id=world_id, federation_id=fed_id, name="Done", storyline_type="feud",
                          status="resolved", heat=70,
                          ai_notes={"blowoff": {"winner_id": a, "loser_id": b, "date": "2026-01-02"}}))
        s.flush()
        s.add_all([StorylineParticipantDB(storyline_id="done", wrestler_id=a, role="protagonist"),
                   StorylineParticipantDB(storyline_id="done", wrestler_id=b, role="antagonist")])
    listed = next(sl for sl in c.get(f"/game/worlds/{world_id}/storylines").json() if sl["id"] == "done")
    assert listed["handshake_until"] == "2026-01-16" and listed["handshake"] is None
    r = c.post(f"/game/federations/{fed_id}/storylines/done/handshake")
    assert r.status_code == 200 and r.json()["until"] == "2026-03-05"
    assert c.post(f"/game/federations/{fed_id}/storylines/done/handshake").status_code == 409
    listed = next(sl for sl in c.get(f"/game/worlds/{world_id}/storylines").json() if sl["id"] == "done")
    assert listed["handshake"]["until"] == "2026-03-05" and listed["handshake_until"] is None
    again = c.post(f"/game/worlds/{world_id}/storylines", json={"wrestler_ids": [b, a], "federation_id": fed_id})
    assert again.status_code == 409 and "until 2026-03-05" in again.text
