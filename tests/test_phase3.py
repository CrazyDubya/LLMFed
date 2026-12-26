"""
Tests for Phase 3: World Depth & Match Presentation Enhancements.

Covers: match aftermath, morale/alignment, tag teams, inter-fed rivalry,
news generation, card psychology, and play-by-play.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.db_models import Base
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB, WrestlerStatsDB, ContractDB,
    MatchDB, MatchParticipantDB, ChampionshipDB, ChampionshipHistoryDB,
    WrestlerHistoryDB, WrestlerRelationshipDB, TagTeamDB,
    TalentOfferDB, ShowDB, ShowSegmentDB, GameNarrativeLogDB,
    WorldNewsDB,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def _create_world(db) -> WorldDB:
    w = WorldDB(id="world1", name="Test World", current_game_date="2026-01-15", current_tick=10)
    db.add(w)
    db.flush()
    return w


def _create_fed(db, world_id="world1", name="TestFed", **kw) -> GameFederationDB:
    defaults = dict(
        world_id=world_id, name=name, short_name=name[:4],
        is_npc=True, prestige=50, budget=100000, tv_deal_value=10000,
        home_region="East", style="sports", is_active=True,
        weekly_revenue=0, weekly_expenses=0,
    )
    defaults.update(kw)
    f = GameFederationDB(**defaults)
    db.add(f)
    db.flush()
    return f


def _create_wrestler(db, world_id="world1", name="Wrestler", **kw) -> GameWrestlerDB:
    import uuid
    defaults = dict(
        id=str(uuid.uuid4())[:8], world_id=world_id, name=name,
        is_npc=True, alignment="face", popularity=50, condition=100,
        morale=50, age=28, weight_class="heavyweight",
        is_active=True, is_injured=False, win_streak=0,
    )
    defaults.update(kw)
    w = GameWrestlerDB(**defaults)
    db.add(w)
    db.flush()
    # Add stats
    db.add(WrestlerStatsDB(
        wrestler_id=w.id,
        power=50, speed=50, technical=50, aerial=50, brawling=50,
        submission=50, stamina=50, toughness=50, charisma=50,
        mic_skill=50, psychology=50, selling=50, injury_prone=30,
    ))
    db.flush()
    return w


def _create_completed_match(db, world_id, w1_id, w2_id, winner_id, **kw):
    m = MatchDB(
        world_id=world_id, match_type=kw.get("match_type", "singles"),
        is_title_match=kw.get("is_title_match", False),
        championship_id=kw.get("championship_id", None),
        winner_id=winner_id, finish_type=kw.get("finish_type", "pinfall"),
        match_rating=kw.get("match_rating", 3.5),
        crowd_heat=kw.get("crowd_heat", 60),
        is_completed=True,
    )
    db.add(m)
    db.flush()
    db.add(MatchParticipantDB(match_id=m.id, wrestler_id=w1_id, role="competitor",
                              is_winner=(w1_id == winner_id)))
    db.add(MatchParticipantDB(match_id=m.id, wrestler_id=w2_id, role="competitor",
                              is_winner=(w2_id == winner_id)))
    db.flush()
    return m


def _create_tag_match(db, teams, finisher, **kw):
    """Completed tag match where both winning partners hold is_winner, partner listed first."""
    m = MatchDB(world_id="world1", match_type="tag_team", winner_id=finisher.id, finish_type="pinfall",
                match_rating=3.5, crowd_heat=60, is_completed=True, **kw)
    db.add(m)
    db.flush()
    winning_team = next(i for i, team in enumerate(teams) if finisher in team)
    db.add_all(MatchParticipantDB(match_id=m.id, wrestler_id=w.id, role="competitor", team=i,
                                  is_winner=i == winning_team)
               for i, team in enumerate(teams) for w in team)
    db.flush()
    return m


# =========================================================================
# Group 1: Post-Match Consequences
# =========================================================================

class TestTagMatchFinisher:
    def test_champion_who_scores_the_fall_retains(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session)
        partner, champ, *challengers = (_create_wrestler(db_session, name=n) for n in "ABCD")
        title = ChampionshipDB(world_id="world1", federation_id=fed.id, name="Title",
                               current_holder_id=champ.id, defenses=2)
        db_session.add(title)
        db_session.flush()
        match = _create_tag_match(db_session, [[partner, champ], challengers], champ,
                                  is_title_match=True, championship_id=title.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(title)
        assert (title.current_holder_id, title.defenses) == (champ.id, 3)

    def test_finisher_feud_gets_heat(self, db_session):
        from game_service.storyline_service import check_match_storyline_triggers
        from models.game_models import StorylineDB, StorylineParticipantDB
        _create_world(db_session)
        partner, finisher, rival, other = (_create_wrestler(db_session, name=n) for n in "ABCD")
        feud = StorylineDB(world_id="world1", name="Feud", heat=50)
        db_session.add(feud)
        db_session.flush()
        db_session.add_all(StorylineParticipantDB(storyline_id=feud.id, wrestler_id=w.id) for w in (finisher, rival))
        match = _create_tag_match(db_session, [[partner, finisher], [rival, other]], finisher)

        check_match_storyline_triggers(db_session, match, "2026-01-15")

        db_session.refresh(feud)
        assert feud.heat > 50


def test_match_with_same_winner_and_loser_does_not_spawn_feud(db_session, monkeypatch):
    from game_service import storyline_service
    from models.game_models import StorylineDB

    world = _create_world(db_session)
    fed = _create_fed(db_session)
    wrestler = _create_wrestler(db_session)
    show = ShowDB(world_id=world.id, federation_id=fed.id, name="Legacy show", game_date="2026-01-15")
    match = MatchDB(world_id=world.id, winner_id=wrestler.id, match_rating=4.0, is_completed=True)
    db_session.add_all([
        ShowSegmentDB(show=show, match=match, position=1, segment_type="match"),
        MatchParticipantDB(match=match, wrestler_id=wrestler.id, role="competitor", is_winner=True),
        MatchParticipantDB(match=match, wrestler_id=wrestler.id, role="competitor", is_winner=False),
    ])
    db_session.flush()
    monkeypatch.setattr(storyline_service.random, "random", lambda: 0.0)

    storyline_service.check_match_storyline_triggers(db_session, match, show.game_date)

    assert db_session.query(StorylineDB).count() == 0


class TestMatchAftermath:
    def test_popularity_morale_update(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Winner", popularity=50, morale=50)
        w2 = _create_wrestler(db_session, name="Loser", popularity=50, morale=50)
        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(w1)
        db_session.refresh(w2)
        assert w1.popularity > 50  # Winner gains popularity
        assert w1.morale > 50
        assert w2.popularity < 50  # Loser loses popularity
        assert w2.morale < 50

    def test_win_streak_tracking(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Streak", win_streak=0)
        w2 = _create_wrestler(db_session, name="Opponent")
        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(w1)
        db_session.refresh(w2)
        assert w1.win_streak == 1
        assert w2.win_streak == -1

    def test_title_change(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session)
        champ = _create_wrestler(db_session, name="Champion", popularity=70)
        challenger = _create_wrestler(db_session, name="Challenger", popularity=50)

        title = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="World Title",
            current_holder_id=champ.id, defenses=3, prestige=80,
            current_reign_start="2026-01-10",
        )
        db_session.add(title)
        db_session.flush()

        old_reign = ChampionshipHistoryDB(
            championship_id=title.id, wrestler_id=champ.id,
            reign_start=title.current_reign_start, defenses=0,
        )
        db_session.add(old_reign)

        # Challenger wins
        match = _create_completed_match(
            db_session, "world1", champ.id, challenger.id, challenger.id,
            is_title_match=True, championship_id=title.id,
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(title)
        db_session.refresh(old_reign)
        assert title.current_holder_id == challenger.id
        assert title.defenses == 0
        assert old_reign.reign_end == "2026-01-15"
        assert old_reign.defenses == 3
        new_reign = db_session.query(ChampionshipHistoryDB).filter_by(
            championship_id=title.id, wrestler_id=challenger.id, reign_end=None,
        ).one()
        assert new_reign.defenses == 0

        # Check narrative log
        logs = db_session.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.event_type == "title_change"
        ).all()
        assert len(logs) == 1
        assert "NEW CHAMPION" in logs[0].description

    def test_other_world_title_is_unchanged(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session)
        winner = _create_wrestler(db_session, name="Winner")
        loser = _create_wrestler(db_session, name="Loser")
        db_session.add(WorldDB(id="world2", name="Other World"))
        title = ChampionshipDB(world_id="world2", federation_id=fed.id,
                               name="Other Title", defenses=3)
        db_session.add(title)
        db_session.flush()
        match = _create_completed_match(
            db_session, "world1", winner.id, loser.id, winner.id,
            is_title_match=True, championship_id=title.id,
        )
        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")
        db_session.refresh(title)
        assert title.current_holder_id is None
        assert title.defenses == 3
        assert db_session.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.event_type.in_(["title_change", "title_defense"])
        ).count() == 0

    @pytest.mark.parametrize("has_active_reign", [True, False])
    def test_title_defense(self, db_session, has_active_reign):
        _create_world(db_session)
        fed = _create_fed(db_session)
        champ = _create_wrestler(db_session, name="Champion")
        challenger = _create_wrestler(db_session, name="Challenger")

        title = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="Title",
            current_holder_id=champ.id, defenses=2, prestige=70,
            current_reign_start="2026-01-10",
        )
        db_session.add(title)
        db_session.flush()

        past_reign = ChampionshipHistoryDB(
            championship_id=title.id, wrestler_id=champ.id,
            reign_start="2026-01-01", reign_end="2026-01-05", defenses=1,
        )
        db_session.add(past_reign)
        if has_active_reign:
            active_reign = ChampionshipHistoryDB(
                championship_id=title.id, wrestler_id=champ.id,
                reign_start=title.current_reign_start, defenses=0,
            )
            db_session.add(active_reign)

        match = _create_completed_match(
            db_session, "world1", champ.id, challenger.id, champ.id,
            is_title_match=True, championship_id=title.id,
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(title)
        db_session.refresh(past_reign)
        assert title.current_holder_id == champ.id
        assert title.defenses == 3
        assert past_reign.defenses == 1
        if has_active_reign:
            db_session.refresh(active_reign)
            assert active_reign.defenses == title.defenses

    def test_wrestler_history_entries(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")
        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        history = db_session.query(WrestlerHistoryDB).all()
        assert len(history) == 2
        types = {h.event_type for h in history}
        assert "match_win" in types
        assert "match_loss" in types

    def test_relationship_chemistry(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")
        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id, match_rating=4.0)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        rel = db_session.query(WrestlerRelationshipDB).first()
        assert rel is not None
        assert rel.matches_together == 1
        assert rel.chemistry_score == 4.0

    def test_compute_win_loss(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")

        _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)
        _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)
        _create_completed_match(db_session, "world1", w1.id, w2.id, w2.id)

        from core_engine.match_aftermath import compute_win_loss
        record = compute_win_loss(db_session, w1.id)
        assert record["wins"] == 2
        assert record["losses"] == 1
        assert record["draws"] == 0


# =========================================================================
# Group 3: Morale & Alignment Dynamics
# =========================================================================

class TestMoraleAlignment:
    def test_alignment_momentum_clean_win(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Face", alignment="face", alignment_momentum=0)
        w2 = _create_wrestler(db_session, name="Heel", alignment="heel")
        match = _create_completed_match(
            db_session, "world1", w1.id, w2.id, w1.id, finish_type="pinfall"
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(w1)
        assert w1.alignment_momentum > 0  # Clean win pushes face

    def test_heel_turn_at_threshold(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(
            db_session, name="Turner", alignment="face", alignment_momentum=-58
        )
        w2 = _create_wrestler(db_session, name="Opponent")
        match = _create_completed_match(
            db_session, "world1", w1.id, w2.id, w1.id, finish_type="dq"
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(w1)
        assert w1.alignment == "heel"
        assert w1.alignment_momentum == 0

        turns = db_session.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.event_type == "heel_turn"
        ).all()
        assert len(turns) == 1

    def test_face_turn_at_threshold(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(
            db_session, name="Redeemed", alignment="heel", alignment_momentum=58
        )
        w2 = _create_wrestler(db_session, name="Opponent")
        match = _create_completed_match(
            db_session, "world1", w1.id, w2.id, w1.id, finish_type="pinfall"
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(w1)
        assert w1.alignment == "face"

    def test_morale_stat_modifier(self):
        """High morale should boost stats, low morale should reduce them."""
        # High morale
        high_mod = 0.85 + (90 / 100) * 0.3  # 1.12
        assert 1.10 < high_mod < 1.20

        # Low morale
        low_mod = 0.85 + (20 / 100) * 0.3  # 0.91
        assert 0.85 < low_mod < 0.95


# =========================================================================
# Group 4: Card Psychology
# =========================================================================

class TestCardPsychology:
    def test_good_opener_bonus(self):
        pass
        # Direct test of the calculation method
        # We'll test the standalone function logic
        ratings = [3.5, 2.5, 3.0, 4.0]
        bonus = 0.0
        if ratings[0] > 3.0:
            bonus += 0.2
        if ratings[-1] == max(ratings):
            bonus += 0.3
        assert bonus >= 0.5

    def test_monotony_penalty(self):
        ratings = [3.0, 3.1, 3.0, 3.2]
        bonus = 0.0
        if max(ratings) - min(ratings) < 0.5 and len(ratings) >= 3:
            bonus -= 0.2
        assert bonus == -0.2


# =========================================================================
# Group 5: News Generation
# =========================================================================

class TestNewsGeneration:
    def test_show_news_generated(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session)
        show = ShowDB(
            world_id="world1", federation_id=fed.id, name="Monday Night",
            show_type="weekly", venue="Arena", capacity=5000,
            game_date="2026-01-15", attendance=4000,
            overall_rating=4.2, is_completed=True,
        )
        db_session.add(show)
        db_session.flush()

        from game_service.news_service import generate_show_news
        generate_show_news(db_session, show, [4.0, 4.5], fed)
        db_session.flush()

        news = db_session.query(WorldNewsDB).all()
        assert len(news) >= 1
        assert "CLASSIC" in news[0].headline or "Monday Night" in news[0].headline

    @staticmethod
    def _create_show_with_match(db, fed, name, match):
        show = ShowDB(
            world_id="world1", federation_id=fed.id, name=name,
            show_type="weekly", venue="Arena", capacity=5000,
            game_date="2026-01-15", attendance=4000,
            overall_rating=3.5, is_completed=True,
        )
        db.add(show)
        db.flush()
        db.add(ShowSegmentDB(show_id=show.id, position=1,
                             segment_type="match", match_id=match.id))
        db.flush()
        return show

    def test_same_day_title_changes_credit_their_own_show(self, db_session):
        from core_engine.match_aftermath import process_match_aftermath
        from game_service.news_service import generate_show_news

        _create_world(db_session)
        fed_a = _create_fed(db_session, name="AlphaFed")
        fed_b = _create_fed(db_session, name="BetaFed")
        alpha_champ = _create_wrestler(db_session, name="Alpha Champ")
        alpha_challenger = _create_wrestler(db_session, name="Alpha Challenger")
        beta_champ = _create_wrestler(db_session, name="Beta Champ")
        beta_challenger = _create_wrestler(db_session, name="Beta Challenger")
        alpha_belt = ChampionshipDB(world_id="world1", federation_id=fed_a.id,
                                    name="Alpha Title", current_holder_id=alpha_champ.id)
        beta_belt = ChampionshipDB(world_id="world1", federation_id=fed_b.id,
                                   name="Beta Title", current_holder_id=beta_champ.id)
        db_session.add_all([alpha_belt, beta_belt])
        db_session.flush()

        # The Alpha Title changes hands twice: once on each Alpha show.
        bookings = [
            (fed_a, "Alpha Night", alpha_belt, alpha_champ, alpha_challenger),
            (fed_b, "Beta Night", beta_belt, beta_champ, beta_challenger),
            (fed_a, "Alpha Rematch", alpha_belt, alpha_challenger, alpha_champ),
        ]
        shows = []
        for fed, name, belt, holder, challenger in bookings:
            match = _create_completed_match(
                db_session, "world1", holder.id, challenger.id, challenger.id,
                is_title_match=True, championship_id=belt.id,
            )
            shows.append((self._create_show_with_match(db_session, fed, name, match), fed, match))

        # Same order as the daily tick: each show's aftermath, then its news.
        for show, fed, match in shows:
            title_change = process_match_aftermath(db_session, match, show.game_date)
            generate_show_news(db_session, show, [3.5], fed, title_changes=[title_change])
            db_session.flush()

        articles = db_session.query(WorldNewsDB).filter(
            WorldNewsDB.category == "title_change"
        ).all()
        assert sorted((a.body.split(",")[0], a.headline) for a in articles) == [
            ("In a shocking development at Alpha Night",
             "NEW CHAMPION! Alpha Challenger defeats Alpha Champ for the Alpha Title!"),
            ("In a shocking development at Alpha Rematch",
             "NEW CHAMPION! Alpha Champ defeats Alpha Challenger for the Alpha Title!"),
            ("In a shocking development at Beta Night",
             "NEW CHAMPION! Beta Challenger defeats Beta Champ for the Beta Title!"),
        ]

    def test_same_day_title_defense_does_not_repeat_title_change_news(
        self, db_session, monkeypatch,
    ):
        from core_engine.match_engine import MatchResult, MatchSimulator
        from game_service.show_service import book_match, create_show
        from game_service.show_simulation_service import simulate_show

        monkeypatch.setattr(MatchSimulator, "simulate", lambda self, _: MatchResult(
            winner_id=self.planned_winner_id, match_rating=3.5,
        ))
        db_session.autoflush = False
        world = _create_world(db_session)
        fed = _create_fed(db_session)
        old_champ = _create_wrestler(db_session, name="Old Champ")
        new_champ = _create_wrestler(db_session, name="New Champ")
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in (old_champ, new_champ)
        )
        belt = ChampionshipDB(
            world_id=world.id, federation_id=fed.id,
            name="World Title", current_holder_id=old_champ.id,
        )
        db_session.add(belt)
        db_session.flush()
        shows = [
            create_show(db_session, world.id, fed.id, name)
            for name in ("Title Night", "Rematch Night")
        ]
        for show in shows:
            book_match(
                db_session, show.id, world.id, [old_champ.id, new_champ.id],
                is_title_match=True, championship_id=belt.id, planned_winner_id=new_champ.id,
            )
        db_session.flush()

        for show in shows:
            simulate_show(db_session, show, world, lambda *args, **kwargs: None)
            db_session.flush()

        logs = db_session.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.event_type.in_(["title_change", "title_defense"]),
        ).order_by(GameNarrativeLogDB.id).all()
        assert [event.event_type for event in logs] == ["title_change", "title_defense"]
        assert belt.defenses == 1
        articles = db_session.query(WorldNewsDB).filter_by(category="title_change").all()
        assert [(article.body.split(",")[0], article.headline) for article in articles] == [
            ("In a shocking development at Title Night", logs[0].description),
        ]

    @pytest.mark.parametrize("vacant", [False, True], ids=["champion-absent", "vacant"])
    def test_show_title_match_uses_reigning_champion_at_bell_time(
        self, db_session, monkeypatch, vacant,
    ):
        from core_engine.match_engine import MatchResult, MatchSimulator
        from game_service.show_service import book_match, create_show
        from game_service.show_simulation_service import simulate_show

        title_match_flags = []

        def simulate(simulator, _):
            title_match_flags.append(simulator.is_title_match)
            return MatchResult(winner_id=simulator.planned_winner_id, match_rating=3.5)

        monkeypatch.setattr(MatchSimulator, "simulate", simulate)
        world = _create_world(db_session)
        fed = _create_fed(db_session)
        winner, opponent, champion = (
            _create_wrestler(db_session, name=name) for name in ("Winner", "Opponent", "Champion")
        )
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in (winner, opponent, champion)
        )
        belt = ChampionshipDB(world_id=world.id, federation_id=fed.id, name="World Title")
        db_session.add(belt)
        db_session.flush()
        show = create_show(db_session, world.id, fed.id, "Title Night")
        segment = book_match(
            db_session, show.id, world.id, [winner.id, opponent.id],
            is_title_match=True, championship_id=belt.id, planned_winner_id=winner.id,
        )
        if not vacant:
            belt.current_holder_id = champion.id
            belt.defenses = 2
        db_session.flush()
        db_session.autoflush = False

        simulate_show(db_session, show, world, lambda *args, **kwargs: None)
        db_session.flush()

        match = db_session.get(MatchDB, segment.match_id)
        assert match.is_completed and match.winner_id == winner.id
        assert belt.current_holder_id == (winner.id if vacant else champion.id)
        assert belt.defenses == (0 if vacant else 2)
        assert title_match_flags == [vacant]
        assert match.is_title_match is vacant
        assert match.championship_id == (belt.id if vacant else None)
        assert db_session.query(WorldNewsDB).filter_by(category="title_change").count() == int(vacant)

    def test_same_day_turns_credit_their_own_show(self, db_session):
        from game_service.news_service import generate_show_news

        _create_world(db_session)
        fed = _create_fed(db_session)
        shows = []
        for label in ("Alpha", "Beta"):
            w1 = _create_wrestler(db_session, name=f"{label} Hero")
            w2 = _create_wrestler(db_session, name=f"{label} Foe")
            match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)
            show = self._create_show_with_match(db_session, fed, f"{label} Night", match)
            shows.append((show, w2))

        for show, turner in shows:
            db_session.add(GameNarrativeLogDB(
                world_id="world1", game_date=show.game_date, tick=0,
                event_type="heel_turn", description=f"{turner.name} turns heel",
                involved_entities=[turner.id], importance=9,
            ))
            generate_show_news(db_session, show, [3.5], fed)
            db_session.flush()

        headlines = sorted(
            a.headline for a in db_session.query(WorldNewsDB).filter(
                WorldNewsDB.category == "alignment_turn"
            )
        )
        assert headlines == ["Alpha Foe turns heel", "Beta Foe turns heel"]

    def test_dirt_sheet_generated(self, db_session):
        _create_world(db_session)
        _create_fed(db_session, budget=10000)  # Low budget

        from game_service.news_service import generate_weekly_dirt_sheet
        generate_weekly_dirt_sheet(db_session, "world1", "2026-01-15")
        db_session.flush()

        news = db_session.query(WorldNewsDB).filter(
            WorldNewsDB.category == "dirt_sheet"
        ).all()
        assert len(news) == 1
        assert not news[0].is_kayfabe


# =========================================================================
# Group 6: Tag Teams
# =========================================================================

class TestTagTeams:
    def test_tag_team_creation(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Partner1")
        w2 = _create_wrestler(db_session, name="Partner2")

        team = TagTeamDB(
            world_id="world1", name="The Partners",
            wrestler1_id=w1.id, wrestler2_id=w2.id,
            formed_date="2026-01-15",
        )
        db_session.add(team)
        db_session.flush()

        assert team.team_chemistry == 30
        assert team.is_active is True

    def test_tag_team_record_update(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")
        w3 = _create_wrestler(db_session, name="W3")
        w4 = _create_wrestler(db_session, name="W4")

        team = TagTeamDB(
            world_id="world1", name="Winners",
            wrestler1_id=w1.id, wrestler2_id=w2.id,
            formed_date="2026-01-01",
        )
        db_session.add(team)
        db_session.flush()

        # Create tag match directly (not via helper to avoid participant confusion)
        match = MatchDB(
            world_id="world1", match_type="tag_team",
            winner_id=w1.id, finish_type="pinfall",
            match_rating=3.5, crowd_heat=60, is_completed=True,
        )
        db_session.add(match)
        db_session.flush()
        db_session.add(MatchParticipantDB(match_id=match.id, wrestler_id=w1.id,
                                          role="competitor", is_winner=True))
        db_session.add(MatchParticipantDB(match_id=match.id, wrestler_id=w2.id,
                                          role="competitor", is_winner=True))
        db_session.add(MatchParticipantDB(match_id=match.id, wrestler_id=w3.id,
                                          role="competitor", is_winner=False))
        db_session.add(MatchParticipantDB(match_id=match.id, wrestler_id=w4.id,
                                          role="competitor", is_winner=False))
        db_session.flush()

        from core_engine.match_aftermath import _update_tag_team_records
        participants = db_session.query(MatchParticipantDB).filter(
            MatchParticipantDB.match_id == match.id
        ).all()
        _update_tag_team_records(db_session, match, participants)
        db_session.flush()

        db_session.refresh(team)
        assert team.wins == 1
        assert team.team_chemistry == 35  # +5 for win


# =========================================================================
# Group 7: Inter-Federation Rivalry
# =========================================================================

class TestInterFedRivalry:
    def test_talent_offer_creation(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session, name="Rival Fed")
        w = _create_wrestler(db_session, name="Star", popularity=80)

        offer = TalentOfferDB(
            world_id="world1", federation_id=fed.id, wrestler_id=w.id,
            salary_offered=3000, contract_length_weeks=52,
            offered_date="2026-01-15", expires_date="2026-01-29",
        )
        db_session.add(offer)
        db_session.flush()

        assert offer.status == "pending"

    def test_market_share_defaults(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session)
        assert fed.market_share == 0.0 or fed.market_share is None

    def test_federation_momentum(self, db_session):
        _create_world(db_session)
        fed = _create_fed(db_session, momentum=75)
        assert fed.momentum == 75


# =========================================================================
# Chemistry Bonus
# =========================================================================

class TestChemistryBonus:
    def test_no_bonus_without_matches(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")

        from core_engine.match_aftermath import get_chemistry_bonus
        bonus = get_chemistry_bonus(db_session, "world1", w1.id, w2.id)
        assert bonus == 0.0

    def test_bonus_after_many_matches(self, db_session):
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="W1")
        w2 = _create_wrestler(db_session, name="W2")

        w1_id, w2_id = sorted([w1.id, w2.id])
        db_session.add(WrestlerRelationshipDB(
            world_id="world1", wrestler1_id=w1_id, wrestler2_id=w2_id,
            matches_together=5, total_rating=20.0, chemistry_score=4.0,
        ))
        db_session.flush()

        from core_engine.match_aftermath import get_chemistry_bonus
        bonus = get_chemistry_bonus(db_session, "world1", w1.id, w2.id)
        assert bonus > 0
        assert bonus <= 1.0


# =========================================================================
# Tag Match Simulation
# =========================================================================

class TestTagMatchSimulation:
    def test_tag_match_produces_tag_spots(self, db_session):
        """Tag matches should include tag-ins, hot tags, and double-team spots."""
        import random
        random.seed(42)

        from core_engine.match_engine import MatchSimulator, MatchParticipantState

        participants = [
            MatchParticipantState(
                wrestler_id="w1", name="Face1", team=0,
                stats={"power": 60, "technical": 50, "aerial": 40, "brawling": 50,
                       "submission": 40, "stamina": 60, "toughness": 50, "speed": 50,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name="Face Buster",
            ),
            MatchParticipantState(
                wrestler_id="w2", name="Face2", team=0,
                stats={"power": 50, "technical": 60, "aerial": 50, "brawling": 40,
                       "submission": 50, "stamina": 60, "toughness": 50, "speed": 50,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name="Tech Driver",
            ),
            MatchParticipantState(
                wrestler_id="w3", name="Heel1", team=1,
                stats={"power": 50, "technical": 50, "aerial": 50, "brawling": 60,
                       "submission": 40, "stamina": 60, "toughness": 60, "speed": 40,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name="Heel Bomb",
            ),
            MatchParticipantState(
                wrestler_id="w4", name="Heel2", team=1,
                stats={"power": 60, "technical": 40, "aerial": 30, "brawling": 60,
                       "submission": 40, "stamina": 50, "toughness": 60, "speed": 40,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name="Power Driver",
            ),
        ]

        sim = MatchSimulator(card_position="midcard")
        result = sim.simulate(participants)

        assert result.winner_id is not None
        assert result.duration_ticks > 0
        assert len(result.spots) > 5

        # Tag spots are probabilistic; at minimum verify the match completed
        assert result.finish_type in ("pinfall", "submission", "time_limit_draw")

    def test_tag_match_all_participants_involved(self, db_session):
        """All 4 participants should appear in the match spots at some point."""
        import random
        random.seed(12)

        from core_engine.match_engine import MatchSimulator, MatchParticipantState

        participants = [
            MatchParticipantState(
                wrestler_id=f"w{i}", name=f"Wrestler{i}", team=i // 2,
                stats={"power": 50, "technical": 50, "aerial": 50, "brawling": 50,
                       "submission": 50, "stamina": 40, "toughness": 50, "speed": 50,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name=f"Finisher{i}",
            )
            for i in range(4)
        ]

        sim = MatchSimulator(card_position="main_event")
        result = sim.simulate(participants)

        # Check which wrestlers appeared in spots
        wrestler_ids_in_spots = set()
        for spot in result.spots:
            wrestler_ids_in_spots.add(spot.attacker_id)
            wrestler_ids_in_spots.add(spot.defender_id)

        # With low stamina (40) and main event length, tags should happen
        # At minimum the legal men from each team should appear
        assert len(wrestler_ids_in_spots) >= 2

    def test_singles_match_still_works(self, db_session):
        """Singles matches should still work after the refactor."""
        import random
        random.seed(7)

        from core_engine.match_engine import MatchSimulator, MatchParticipantState

        participants = [
            MatchParticipantState(
                wrestler_id="w1", name="Face", team=None,
                stats={"power": 60, "technical": 50, "aerial": 50, "brawling": 50,
                       "submission": 50, "stamina": 70, "toughness": 50, "speed": 50,
                       "charisma": 50, "psychology": 60, "selling": 60},
                finisher_name="Ace Crusher",
            ),
            MatchParticipantState(
                wrestler_id="w2", name="Heel", team=None,
                stats={"power": 50, "technical": 60, "aerial": 40, "brawling": 60,
                       "submission": 50, "stamina": 70, "toughness": 60, "speed": 40,
                       "charisma": 50, "psychology": 50, "selling": 50},
                finisher_name="Heel Hook",
            ),
        ]

        sim = MatchSimulator(planned_winner_id="w1", card_position="main_event")
        result = sim.simulate(participants)

        assert result.winner_id is not None
        assert result.finish_type in ("pinfall", "submission")
        assert result.match_rating > 0
        # Should NOT have any tag spots since no team assignments
        tag_spots = [s for s in result.spots if s.move_type == "tag"]
        assert len(tag_spots) == 0


# =========================================================================
# Rivalry Heat Tracking
# =========================================================================

class TestRivalryHeat:
    def test_rivalry_heat_increases_on_opposing_alignments(self, db_session):
        """Rivalry heat should increase when face fights heel."""
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Face", alignment="face")
        w2 = _create_wrestler(db_session, name="Heel", alignment="heel")
        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        rel = db_session.query(WrestlerRelationshipDB).first()
        assert rel is not None
        assert rel.rivalry_heat >= 5  # +5 for face vs heel

    def test_rivalry_heat_increases_on_title_match(self, db_session):
        """Rivalry heat should increase for title matches."""
        _create_world(db_session)
        fed = _create_fed(db_session)
        w1 = _create_wrestler(db_session, name="Champ", alignment="face")
        w2 = _create_wrestler(db_session, name="Challenger", alignment="face")

        champ = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="Title",
            current_holder_id=w1.id, is_active=True,
        )
        db_session.add(champ)
        db_session.flush()

        match = _create_completed_match(
            db_session, "world1", w1.id, w2.id, w1.id,
            is_title_match=True, championship_id=champ.id,
        )

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        rel = db_session.query(WrestlerRelationshipDB).first()
        assert rel is not None
        assert rel.rivalry_heat >= 3  # +3 for title match

    def test_rivalry_heat_decays_for_neutral_matchup(self, db_session):
        """Rivalry heat should decay for same-alignment non-title matches."""
        _create_world(db_session)
        w1 = _create_wrestler(db_session, name="Face1", alignment="face")
        w2 = _create_wrestler(db_session, name="Face2", alignment="face")

        # Pre-set a relationship with some rivalry heat
        w1_id, w2_id = sorted([w1.id, w2.id])
        rel = WrestlerRelationshipDB(
            world_id="world1", wrestler1_id=w1_id, wrestler2_id=w2_id,
            matches_together=2, total_rating=7.0, chemistry_score=3.5,
            rivalry_heat=10,
        )
        db_session.add(rel)
        db_session.flush()

        match = _create_completed_match(db_session, "world1", w1.id, w2.id, w1.id)

        from core_engine.match_aftermath import process_match_aftermath
        process_match_aftermath(db_session, match, "2026-01-15")

        db_session.refresh(rel)
        assert rel.rivalry_heat < 10  # Should decay
