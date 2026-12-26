"""Contract clauses: creative control, a title guarantee and no trades, offered in renewals."""

import pytest

from game_service import clause_service as clauses, contract_renewal_service as renewals
from models.game_models import (
    ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
)
from tests.test_contract_renewals import TODAY, Feed, _promoter_world, _row, _run, _wrestler
from tests.test_contract_renewals import db  # noqa: F401  (pytest fixture)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


def _talks(db, wid="star"):  # noqa: F811
    _promoter_world(db)
    _wrestler(db, wid, popularity=70)
    _run(db)
    return _row(db, wid)


def test_clauses_lower_what_they_take(db):  # noqa: F811
    row = _talks(db)
    offer = row.ask_salary * 0.85
    renewals.promoter_offer(db, row, offer, None, TODAY, Feed().log, clauses=["no_trade", "creative_control"])
    assert row.status == "signed"
    contract = db.get(ContractDB, "c-star")
    assert set(contract.clauses) == {"no_trade", "creative_control"}
    assert contract.clauses["no_trade"]["since"] == TODAY


def test_without_clauses_the_same_offer_is_short(db):  # noqa: F811
    row = _talks(db)
    renewals.promoter_offer(db, row, row.ask_salary * 0.85, None, TODAY, Feed().log)
    assert row.status == "countered" and db.get(ContractDB, "c-star").clauses is None


def test_counter_carries_the_clauses(db):  # noqa: F811
    row = _talks(db)
    renewals.promoter_offer(db, row, row.ask_salary * 0.8, None, TODAY, Feed().log, clauses=["title_guarantee"])
    assert row.status == "countered" and row.counter_salary < row.ask_salary
    assert renewals.serialize(db, row)["offer_clauses"] == ["title_guarantee"]
    renewals.promoter_accept_counter(db, row, TODAY, Feed().log)
    guarantee = db.get(ContractDB, "c-star").clauses["title_guarantee"]
    assert guarantee == {"since": TODAY, "due": "2026-06-30", "status": "open"}


def test_unknown_clause_is_refused(db):  # noqa: F811
    row = _talks(db)
    with pytest.raises(clauses.ClauseError):
        renewals.promoter_offer(db, row, row.ask_salary, None, TODAY, Feed().log, clauses=["final_say"])


def test_creative_control_refuses_a_planned_loss(db):  # noqa: F811
    _promoter_world(db)
    _wrestler(db, "boss")
    _wrestler(db, "kid")
    db.get(ContractDB, "c-boss").clauses = clauses.build(["creative_control"], TODAY)
    db.flush()
    clauses.check_planned_finish(db, ["boss", "kid"], "boss")
    clauses.check_planned_finish(db, ["boss", "kid"], None)
    with pytest.raises(clauses.ClauseError, match="Boss has creative control"):
        clauses.check_planned_finish(db, ["boss", "kid"], "kid")


def test_no_trade_blocks_deals(db):  # noqa: F811
    from game_service import promoter_deal_service as deals
    _promoter_world(db)
    _wrestler(db, "stay", ends="2027-05-01")
    db.get(ContractDB, "c-stay").clauses = clauses.build(["no_trade"], TODAY)
    db.flush()
    assert deals._blockers(db, "w", ["stay"]) == {"stay": "has a no-trade clause"}


def _title_match(db, wid, date):  # noqa: F811
    db.add(ShowDB(id=f"s-{date}", world_id="w", federation_id="home", name="Show", game_date=date,
                  is_completed=True))
    db.add(MatchDB(id=f"m-{date}", world_id="w", is_completed=True, is_title_match=True))
    db.flush()
    db.add(ShowSegmentDB(show_id=f"s-{date}", position=1, segment_type="match", match_id=f"m-{date}"))
    db.add(MatchParticipantDB(match_id=f"m-{date}", wrestler_id=wid, role="competitor", team=0))
    db.flush()


def test_title_guarantee_kept_or_broken_once(db):  # noqa: F811
    _promoter_world(db)
    _wrestler(db, "kept", ends="2027-05-01")
    _wrestler(db, "broke", ends="2027-05-01", morale=60)
    for wid in ("kept", "broke"):
        db.get(ContractDB, f"c-{wid}").clauses = clauses.build(["title_guarantee"], TODAY)
    db.flush()
    _title_match(db, "kept", "2026-05-10")
    lines = []
    assert clauses.weekly(db, "w", "2026-05-14", notify=lambda line, fid: lines.append((line, fid))) == [
        {"contract_id": "c-kept", "wrestler_id": "kept", "status": "kept"}]
    assert clauses.weekly(db, "w", "2026-06-30") == []
    out = clauses.weekly(db, "w", "2026-07-01", notify=lambda line, fid: lines.append((line, fid)))
    assert out == [{"contract_id": "c-broke", "wrestler_id": "broke", "status": "broken"}]
    assert db.get(GameWrestlerDB, "broke").morale == 50
    assert lines == [("[CONTRACT] Broke's guaranteed title match never came. They're unhappy about it.", "home")]
    assert clauses.weekly(db, "w", "2026-07-08") == []


def test_booking_route_honours_creative_control(booking_client):  # noqa: F811
    b = booking_client
    a, z = b.wrestler_ids
    with b.sessions.begin() as s:
        existing = s.query(ContractDB).filter_by(
            world_id=b.world_id, federation_id=b.federation_id, wrestler_id=a, status="active",
        ).first()
        if existing is not None:
            existing.clauses = clauses.build(["creative_control"], "2026-01-04")
        else:
            s.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=a, status="active",
                             salary_weekly=1000, start_date="2026-01-01", end_date="2027-01-01",
                             clauses=clauses.build(["creative_control"], "2026-01-04")))
    r = b.client.post(f"/game/shows/{b.show_id}/matches", json={"participant_ids": [a, z], "planned_winner_id": z})
    assert r.status_code == 400 and "creative control" in r.json()["message"]
    assert b.client.post(f"/game/shows/{b.show_id}/matches",
                         json={"participant_ids": [a, z], "planned_winner_id": a}).status_code == 201
