"""A tiny in-memory world for service tests: one line per row a test needs."""

from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    PlayerDB, ShowDB, ShowSegmentDB, UserDB, WorldDB, WrestlerStatsDB,
)

TODAY = "2026-03-02"  # a Monday


class Small:
    """A world and shortcuts for filling it. Everything is flushed as it's made."""

    def __init__(self, db, today=TODAY, config=None):
        self.db = db
        self.world = self.add(WorldDB(id="w", name="Small", current_game_date=today, current_tick=1,
                                      world_config={"seed": 1, **(config or {})}))
        self.lines, self.logged, self.private = [], [], []

    def add(self, row):
        self.db.add(row)
        self.db.flush()
        return row

    def fed(self, fid, **kw):
        kw = {"name": fid.title(), "short_name": fid.upper(), "is_npc": True, "is_active": True, "budget": 500_000,
              "prestige": 50, **kw}
        return self.add(GameFederationDB(id=fid, world_id="w", **kw))

    def wrestler(self, wid, fed=None, salary=1000, ends=None, stats=None, **kw):
        kw = {"name": wid.title(), "popularity": 50, "morale": 60, "alignment": "face", "is_npc": True,
              "is_active": True, "condition": 100, **kw}
        row = self.add(GameWrestlerDB(id=wid, world_id="w", **kw))
        self.add(WrestlerStatsDB(wrestler_id=wid, **(stats or {})))
        if fed:
            self.add(ContractDB(id=f"c-{wid}", world_id="w", wrestler_id=wid, federation_id=fed, status="active",
                                salary_weekly=salary, start_date="2025-06-01", end_date=ends))
        return row

    def title(self, tid, fed, holder=None, since="2026-01-01", **kw):
        row = self.add(ChampionshipDB(id=tid, world_id="w", federation_id=fed, current_holder_id=holder,
                                      current_reign_start=since if holder else None,
                                      **{"name": tid.title(), "prestige": 50, **kw}))
        if holder:
            self.add(ChampionshipHistoryDB(championship_id=tid, wrestler_id=holder, reign_start=since))
        return row

    def show(self, sid, fed, day=None, **kw):
        kw = {"name": sid.title(), "show_type": "weekly_tv", **kw}
        return self.add(ShowDB(id=sid, world_id="w", federation_id=fed,
                               game_date=day or self.world.current_game_date, **kw))

    def match(self, mid, winners, losers, show=None, position=1, **kw):
        """A finished match. With no winners named it's a draw between the losers."""
        kw = {"match_type": "singles", "finish_type": "pinfall", "match_rating": 3.0, "is_completed": True, **kw}
        match = self.add(MatchDB(id=mid, world_id="w", winner_id=winners[0] if winners else None, **kw))
        for wid in [*winners, *losers]:
            self.add(MatchParticipantDB(match_id=mid, wrestler_id=wid, role="competitor", is_winner=wid in winners))
        if show:
            self.add(ShowSegmentDB(id=f"s-{mid}", show_id=show, match_id=mid, position=position,
                                   segment_type="match", is_completed=match.is_completed))
        return match

    # what services call to tell people things
    def log(self, event_type, description, involved=None, importance=5, **_):
        self.logged.append((event_type, description))

    def tell(self, text, **who):
        self.private.append((text, who))


@contextmanager
def small_world(**kw):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield Small(db, **kw)
    finally:
        db.close()
        engine.dispose()


class Api:
    """The real routes over a small world. ``as_user`` says who is asking; ``player`` gives them a seat."""

    def __init__(self, small, client, token):
        self.small, self.client, self._token = small, client, token

    def player(self, user_id, *, fed=None, wrestler=None, manager=None):
        if self.small.db.get(UserDB, user_id) is None:
            self.small.add(UserDB(id=user_id, username=user_id, email=f"{user_id}@example.test", password_hash="x"))
        return self.small.add(PlayerDB(
            user_id=user_id, world_id="w", player_type="promoter" if fed else "manager" if manager else "wrestler",
            federation_id=fed, wrestler_id=wrestler, manager_id=manager, is_active=True))

    def as_user(self, user_id):
        self._token.user_id = user_id
        return self

    def get(self, path, status=200, **kw):
        return self._read(self.client.get(f"/game{path}", **kw), status)

    def post(self, path, body=None, status=200, **kw):
        return self._read(self.client.post(f"/game{path}", json=body, **kw), status)

    def put(self, path, body=None, status=200, **kw):
        return self._read(self.client.put(f"/game{path}", json=body, **kw), status)

    def delete(self, path, status=200, **kw):
        return self._read(self.client.delete(f"/game{path}", **kw), status)

    @staticmethod
    def _read(response, status):
        assert response.status_code == status, f"{response.status_code}: {response.text[:600]}"
        return response.json() if response.content else None
