"""Contract signing angle: ends clean or in a brawl, and books the match at the next pay-per-view."""

import random

import pytest

from game_service import angle_service, contract_signing_service as signing
from models.game_models import ContractDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture
from tests.test_stable_split import _seed
from tests.test_stable_split import db  # noqa: F401  (pytest fixture)


def _ppv(db, date="2026-03-29", sid="ppv", **kw):  # noqa: F811
    show = ShowDB(id=sid, world_id="w1", federation_id="f1", name="Mayhem PPV", show_type="ppv", game_date=date,
                  **kw)
    db.add(show)
    db.flush()
    return show


def _run(db, show, seg):  # noqa: F811
    random.seed(5)
    return angle_service.run(db, seg, show, show.game_date, lambda *a, **k: None)


def test_needs_a_ppv_on_the_calendar(db):  # noqa: F811
    show, p = _seed(db)
    _ppv(db, date="2026-02-01", sid="past")
    _ppv(db, date="2026-04-01", sid="gone", is_canceled=True)
    with pytest.raises(ValueError, match="pay-per-view"):
        angle_service.add_to_card(db, show, "signing", p["Ace"], p["Loner"], position=1)


def test_clean_signing_books_the_ppv_match(db):  # noqa: F811
    show, p = _seed(db)
    _ppv(db, date="2026-04-26", sid="later")
    ppv = _ppv(db)
    seg = angle_service.add_to_card(db, show, "signing", p["Ace"], p["Loner"], position=1)
    assert seg.angle["ends"] == "clean" and seg.description == "Contract signing: Ace and Loner"
    condition = p["Ace"].condition
    rating, lines = _run(db, show, seg)
    assert "Ace and Loner both signed." in lines and "Ace vs Loner is signed for Mayhem PPV." in lines
    booked = seg.angle["booked"]
    assert booked["show_id"] == ppv.id
    match = db.get(MatchDB, booked["match_id"])
    assert match.notes["signed_at"]["ended"] == "clean"
    assert {pp.wrestler_id for pp in db.query(MatchParticipantDB).filter_by(match_id=match.id)} == \
        {p["Ace"].id, p["Loner"].id}
    assert db.query(ShowSegmentDB).filter_by(show_id=ppv.id).count() == 1
    assert p["Ace"].condition == condition


def test_brawl_heats_more_and_bangs_them_up(db):  # noqa: F811
    results = {}
    for ends in ("clean", "brawl"):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from models.db_models import Base
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        s = sessionmaker(bind=engine)()
        show, p = _seed(s)
        _ppv(s)
        seg = angle_service.add_to_card(s, show, "signing", p["Ace"], p["Loner"], position=1, ends=ends)
        rating, lines = _run(s, show, seg)
        from game_service.storyline_service import _find_storyline_between
        feud = _find_storyline_between(s, p["Ace"].id, p["Loner"].id, "w1")
        results[ends] = (rating, feud.heat, p["Ace"].condition, lines[1])
        s.close()
        engine.dispose()
    assert results["brawl"][0] > results["clean"][0]
    assert results["brawl"][1] > results["clean"][1]
    assert results["brawl"][2] == results["clean"][2] - angle_service.BRAWL_CONDITION_COST
    assert results["brawl"][3] == "The table went over and Ace and Loner brawled."


def test_match_that_cannot_be_booked_still_airs(db):  # noqa: F811
    show, p = _seed(db)
    ppv = _ppv(db)
    seg = angle_service.add_to_card(db, show, "signing", p["Ace"], p["Loner"], position=1)
    p["Ace"].gender, p["Loner"].gender = "male", "female"   # men face men unless the world says otherwise
    db.flush()
    rating, lines = _run(db, show, seg)
    assert seg.angle["booked"] is None and seg.is_completed
    assert any("isn't set yet" in line for line in lines)
    assert db.query(ShowSegmentDB).filter_by(show_id=ppv.id).count() == 0


def test_route_books_a_signing(booking_client):  # noqa: F811
    b = booking_client
    with b.sessions.begin() as s:
        for wid in b.wrestler_ids:
            s.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id,
                             wrestler_id=wid, start_date="2026-01-01"))
    r = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "signing", "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": b.wrestler_ids[1]})
    assert r.status_code == 400 and "pay-per-view" in r.json()["message"]
    with b.sessions.begin() as s:
        s.add(ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Big One", show_type="ppv",
                     game_date="2026-02-01"))
    r = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "signing", "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": b.wrestler_ids[1],
        "ends": "brawl"})
    assert r.status_code == 201, r.text
    with b.sessions() as s:
        assert s.get(ShowSegmentDB, r.json()["id"]).angle["ends"] == "brawl"
    assert b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "signing", "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": b.wrestler_ids[1],
        "ends": "riot"}).status_code == 422


def test_next_ppv_is_the_first_unplayed_one_after_the_show(db):  # noqa: F811
    show, _ = _seed(db)
    _ppv(db, date="2026-05-01", sid="b")
    _ppv(db, date="2026-04-01", sid="a")
    assert signing.next_ppv(db, show).id == "a"
