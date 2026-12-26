"""What a content pack may hold (game_service.content_pack_service). Unknown parts of a file are dropped."""

from typing import Annotated, List, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, model_validator

from core_engine.crowd import home_region


def _clean(value: str) -> str:
    value = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    if not value:
        raise ValueError("There's an empty line.")
    if any(ch in value for ch in "<>{}"):
        raise ValueError(f"Leave out < > {{ }} in \"{value}\".")
    return value


def _town(value: str) -> str:
    if home_region(value) is None:
        raise ValueError(f"Write \"{value}\" as Town, ST or Town, Country.")
    return value


Line = Annotated[str, Field(min_length=1, max_length=60), AfterValidator(_clean)]
Town = Annotated[Line, AfterValidator(_town)]


def _different(what: str, lines: List[str], least: int) -> None:
    if lines and len(lines) < least:
        raise ValueError(f"List at least {least} {what}, or none.")
    if len({x.lower() for x in lines}) != len(lines):
        raise ValueError(f"Two {what} are the same.")


class Names(BaseModel):
    male: List[Line] = Field(default_factory=list, max_length=300)
    female: List[Line] = Field(default_factory=list, max_length=300)
    neutral: List[Line] = Field(default_factory=list, max_length=300)
    surnames: List[Line] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _enough(self) -> "Names":
        for what, lines in (("male names", self.male), ("female names", self.female), ("neutral names", self.neutral), ("surnames", self.surnames)):
            _different(what, lines, 10)
        return self


class Building(BaseModel):
    name: Line
    town: Town
    size: Literal["club", "arena", "stadium"]


class Sponsor(BaseModel):
    name: Line
    kind: Literal["family", "ratings", "local"]


class Celebrity(BaseModel):
    name: Line
    known_for: Line
    fame: int = Field(ge=1, le=5)
    athlete: bool = False


class ContentPack(BaseModel):
    title: Line
    names: Optional[Names] = None
    towns: List[Town] = Field(default_factory=list, max_length=300)
    buildings: List[Building] = Field(default_factory=list, max_length=200)
    networks: List[Line] = Field(default_factory=list, max_length=30)
    sponsors: List[Sponsor] = Field(default_factory=list, max_length=30)
    celebrities: List[Celebrity] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def _useful(self) -> "ContentPack":
        _different("towns", self.towns, 5)
        _different("networks", self.networks, 3)
        _different("sponsors", [s.name for s in self.sponsors], 3)
        _different("celebrities", [c.name for c in self.celebrities], 3)
        if not (self.names or self.towns or self.buildings or self.networks or self.sponsors or self.celebrities):
            raise ValueError("There's nothing in it.")
        return self
