"""The world creation wizard's options."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.domain import Ruleset

WorldSize = Literal["small", "medium", "large"]

# How much the LLM is asked to make, by world size.
SIZE_COUNTS: dict[str, dict[str, int]] = {
    "small": {"regions": 4, "settlements": 6, "points": 5},
    "medium": {"regions": 6, "settlements": 10, "points": 8},
    "large": {"regions": 8, "settlements": 14, "points": 12},
}

CLASS_COUNTS = {Ruleset.FIVE_E: 6, Ruleset.HOMEBREW: 5, Ruleset.NARRATIVE: 4}


class WorldSettings(BaseModel):
    prompt: str = Field(
        ...,
        min_length=3,
        max_length=4000,
        description="Free-text pitch for the world, e.g. 'a drowned empire ruled by pirate queens'",
    )
    genre: str = Field("high fantasy", max_length=80)
    tone: str = Field("adventurous", max_length=80, description="e.g. grim, heroic, whimsical, horror")
    magic_level: Literal["none", "low", "medium", "high"] = "medium"
    tech_level: Literal[
        "stone age", "bronze age", "medieval", "renaissance", "industrial", "modern", "futuristic"
    ] = "medieval"
    world_size: WorldSize = "medium"
    race_count: int = Field(4, ge=1, le=10)
    faction_count: int = Field(4, ge=1, le=10)
    content_rating: Literal["family", "teen", "mature"] = "teen"
    ruleset: Ruleset = Ruleset.FIVE_E
    npcs_per_settlement: int = Field(2, ge=1, le=4)
    notes: str = Field("", max_length=2000, description="Anything else the world must include or avoid")
    seed: int | None = Field(None, description="Map seed; random if empty")
    world_pace: Literal["still", "slow", "normal", "fast"] = Field(
        "normal", description="How much happens in the world each time the player rests"
    )
    skills: Literal["standard", "generated"] = Field(
        "standard", description="The standard twelve skills, or names the AI writes for this world"
    )
    skill_pace: float = Field(1.0, ge=0.25, le=10.0, description="Multiplies the XP every skill action gives")
    review_steps: bool = Field(
        False, description="Pause after each world-building step so the player can look it over, edit or redo it"
    )
    offscreen_fall: bool = Field(
        False, description="Towns can be destroyed and named people can die while the player is away"
    )

    @property
    def counts(self) -> dict[str, int]:
        return {
            **SIZE_COUNTS[self.world_size],
            "races": self.race_count,
            "factions": self.faction_count,
            "classes": CLASS_COUNTS[self.ruleset],
        }
