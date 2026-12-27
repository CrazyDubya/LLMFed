"""Mentorship: veterans teach rookies their best skill week by week, up to a cap."""

import pytest

from game_service import mentorship_service as mentors
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, MentorshipDB, WrestlerStatsDB
from tests.test_incidents import TODAY
from tests.test_incidents import db  # noqa: F401  (pytest fixture)


def _w(db, wid, *, years, psych, fed="home", phase=None, **skills):  # noqa: F811
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), experience_years=years,
                          career_phase=phase or ("rookie" if years <= 1 else "prime")))
    db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wid, psychology=psych, work_ethic=60, **skills))
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=1000, start_date="2026-01-01", end_date="2027-01-01"))
    db.flush()


def _fed(db):  # noqa: F811
    return db.get(GameFederationDB, "home")


def _psych(db, wid):  # noqa: F811
    return db.query(WrestlerStatsDB).filter_by(wrestler_id=wid).one().psychology


def test_cap_sits_below_the_mentor_and_never_above_80():
    assert mentors.cap_for(70) == 65
    assert mentors.cap_for(95) == mentors.SKILL_CAP == 80
    assert mentors.cap_for(None) == 45


def test_assign_checks_who_can_teach_and_learn(db):  # noqa: F811
    _w(db, "vet", years=12, psych=75)
    _w(db, "kid", years=1, psych=40)
    _w(db, "mid", years=5, psych=60)
    _w(db, "dull", years=15, psych=40)
    _w(db, "away", years=1, psych=40, fed="away")
    fed = _fed(db)
    for mentor, protege, words in (("vet", "vet", "different"), ("vet", "away", "signed"),
                                   ("mid", "kid", "isn't a veteran"), ("vet", "mid", "past the rookie"),
                                   ("dull", "kid", "skill of 60")):
        with pytest.raises(mentors.MentorshipError, match=words):
            mentors.assign(db, fed, mentor, protege, TODAY)
    m = mentors.assign(db, fed, "vet", "kid", TODAY)
    assert m.is_active and m.started_date == TODAY
    _w(db, "kid2", years=0, psych=30)
    with pytest.raises(mentors.MentorshipError, match="already"):
        mentors.assign(db, fed, "vet", "kid2", TODAY)


def test_weekly_lessons_climb_to_the_cap_and_graduate(db):  # noqa: F811
    _w(db, "vet", years=12, psych=60)
    _w(db, "kid", years=1, psych=52)
    m = mentors.assign(db, _fed(db), "vet", "kid", TODAY)
    lines = []
    for week in range(5):
        mentors.weekly(db, _fed(db), f"2026-04-{week * 7 + 2:02d}", notify=lines.append)
    assert _psych(db, "kid") == 55            # 60 - 5
    assert not m.is_active and m.ended_date == "2026-04-16"
    assert lines == ["[MENTORSHIP] Kid has learned all Vet can teach them about ring psychology."]
    mentors.weekly(db, _fed(db), "2026-04-30")
    assert _psych(db, "kid") == 55


def test_pairing_ends_when_someone_leaves(db):  # noqa: F811
    _w(db, "vet", years=12, psych=75)
    _w(db, "kid", years=1, psych=40)
    m = mentors.assign(db, _fed(db), "vet", "kid", TODAY)
    db.get(ContractDB, "c-vet").status = "expired"
    db.flush()
    assert mentors.weekly(db, _fed(db), "2026-04-02") == [{"mentorship_id": m.id, "event": "ended"}]
    assert _psych(db, "kid") == 40 and not m.is_active


def test_overview_and_ending_a_pairing(db):  # noqa: F811
    _w(db, "vet", years=12, psych=75)
    _w(db, "vet2", years=10, psych=70, phase="veteran")
    _w(db, "kid", years=1, psych=40)
    _w(db, "kid2", years=0, psych=30)
    m = mentors.assign(db, _fed(db), "vet", "kid", TODAY)
    view = mentors.overview(db, _fed(db))
    assert [(p["mentor"], p["protege"], p["cap"]) for p in view["pairs"]] == [("Vet", "Kid", 70)]
    assert [x["name"] for x in view["mentors"]] == ["Vet2"]
    assert [x["name"] for x in view["rookies"]] == ["Kid2"]
    mentors.end(db, _fed(db), m.id, "2026-04-05")
    assert db.get(MentorshipDB, m.id).ended_date == "2026-04-05"
    with pytest.raises(mentors.MentorshipError, match="already ended"):
        mentors.end(db, _fed(db), m.id, "2026-04-05")
    with pytest.raises(mentors.MentorshipError, match="isn't at your promotion"):
        mentors.end(db, db.get(GameFederationDB, "away"), m.id, "2026-04-05")


def test_a_mentor_teaches_their_best_skill_then_the_next(db):  # noqa: F811
    _w(db, "flier", years=12, psych=70, aerial=90)
    _w(db, "kid", years=1, psych=40, aerial=79)
    m = mentors.assign(db, _fed(db), "flier", "kid", TODAY)
    assert m.skill_focus == "aerial"
    assert mentors.overview(db, _fed(db))["pairs"][0]["skill_name"] == "flying"
    mentors.weekly(db, _fed(db), "2026-04-02")
    assert not m.is_active and _psych(db, "kid") == 40
    kid = db.query(WrestlerStatsDB).filter_by(wrestler_id="kid").one()
    assert kid.aerial == 80
    # Flying is as far as it goes; next they learn to tell a story
    again = mentors.assign(db, _fed(db), "flier", "kid", "2026-04-09")
    assert again.skill_focus == "psychology"
    mentors.end(db, _fed(db), again.id, "2026-04-09")
    kid.psychology = 65
    db.flush()
    with pytest.raises(mentors.MentorshipError, match="nothing left to learn"):
        mentors.assign(db, _fed(db), "flier", "kid", "2026-04-09")


def test_an_ai_promotion_pairs_each_rookie_once(db):  # noqa: F811
    from game_service.wrestler_lifecycle_service import auto_assign_mentors
    _w(db, "talker", years=12, psych=50, phase="veteran", mic_skill=70)
    _w(db, "kid", years=1, psych=40)
    auto_assign_mentors(db, _fed(db), TODAY)
    db.flush()
    m = db.query(MentorshipDB).one()
    assert (m.mentor_id, m.protege_id, m.skill_focus) == ("talker", "kid", "mic_skill")
    mentors.end(db, _fed(db), m.id, TODAY)
    db.flush()
    auto_assign_mentors(db, _fed(db), TODAY)
    db.flush()
    assert db.query(MentorshipDB).count() == 1
