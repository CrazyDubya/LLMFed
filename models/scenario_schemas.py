"""A scenario a host wrote: the start, the goal and the deadline (game_service.scenario_service plays it)."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# What each goal can be set to, and how it reads.
GOAL_RANGES = {
    "budget": (1_000, 100_000_000), "prestige": (1, 100), "prestige_rank": (1, 10),
    "fans_multiple": (1.1, 20), "star": (1, 100),
}


class CustomScenario(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    pitch: str = Field(default="", max_length=300)
    premise: str = Field(default="", max_length=500)
    weeks: int = Field(ge=4, le=520)
    kind: Literal["budget", "prestige", "prestige_rank", "fans_multiple", "star"]
    target: float
    start_budget: float = Field(default=50_000, ge=1_000, le=10_000_000)
    start_prestige: int = Field(default=20, ge=1, le=90)
    bankrupt_loses: bool = False

    @field_validator("title", "pitch", "premise")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator(mode="after")
    def _possible(self) -> "CustomScenario":
        if not self.title:
            raise ValueError("Give the scenario a title.")
        low, high = GOAL_RANGES[self.kind]
        if not low <= self.target <= high:
            raise ValueError(f"That goal takes a number from {low:,} to {high:,}.")
        if self.kind in ("prestige_rank", "prestige", "star"):
            self.target = float(round(self.target))
        if self.kind == "budget" and self.target <= self.start_budget:
            raise ValueError("The goal has to be more money than you start with.")
        if self.kind == "prestige" and self.target <= self.start_prestige:
            raise ValueError("The goal has to be more prestige than you start with.")
        return self
