import uuid

from sqlalchemy import Column, ForeignKey, Integer, JSON, String

from models.db_models import Base


class PromoterTournamentDB(Base):
    __tablename__ = "promoter_tournaments"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    bracket = Column(JSON, nullable=False)
    revision = Column(Integer, nullable=False)

    __mapper_args__ = {"version_id_col": revision}


class TournamentBoutBookingDB(Base):
    __tablename__ = "tournament_bout_bookings"

    id = Column(String, ForeignKey("matches.id"), primary_key=True)
    tournament_id = Column(String, ForeignKey("promoter_tournaments.id"), nullable=False, index=True)
    show_id = Column(String, ForeignKey("shows.id"), nullable=False, index=True)
    bout_id = Column(String, nullable=False)
    outcome = Column(String(20), nullable=True)
