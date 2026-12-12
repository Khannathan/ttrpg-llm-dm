"""The world creation wizard's options."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.domain import Ruleset
from app.worldgen import scale

WorldSize = Literal["small", "medium", "large", "huge", "epic"]

# How much the LLM is asked to make, by world size: see app/worldgen/scale.py.
SIZE_COUNTS = scale.table()

# Add-on rulesets: checkboxes that add mechanics on top of the base ruleset. Each one
# turns on when its stage of the plan is built; until then the wizard shows it greyed out.
AddOn = Literal["free_rein", "artifacts_of_power", "manpower", "building"]
ADDONS: dict[str, dict[str, str | bool]] = {
    "free_rein": {"label": "Free rein", "ready": True,
                  "text": "The AI sets the world's numbers itself (card values, foe strength, and more with each update) and balances its own work through simulated fights."},
    "artifacts_of_power": {"label": "Artifacts of Power", "ready": True,
                           "text": "World bosses guard one-of-a-kind artifacts that level up, tier up and evolve."},
    "manpower": {"label": "Manpower and armies", "ready": True,
                 "text": "Recruit people to build, gather, staff and fight; defend towns and go to war."},
    "building": {"label": "Building and guilds", "ready": True,
                 "text": "Found guilds, build villages and cities, and run shops."},
}  # fmt: skip

def addon_on(store: object, addon: str) -> bool:
    """Whether a world (by its stored settings) has an add-on ruleset on."""
    settings = store.get_meta("settings") or {}  # type: ignore[attr-defined]
    return addon in (settings.get("addons") or []) and bool(ADDONS.get(addon, {}).get("ready"))


CLASS_COUNTS = {Ruleset.FIVE_E: 6}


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
    race_count: int | None = Field(
        None, ge=1, le=scale.MAX_PICK, description="Peoples on the first continent; empty = by world size"
    )
    faction_count: int | None = Field(
        None, ge=1, le=scale.MAX_PICK, description="Factions on each continent; empty = by world size"
    )
    content_rating: Literal["family", "teen", "mature"] = "teen"
    ruleset: Ruleset = Ruleset.FIVE_E

    @field_validator("ruleset", mode="before")
    @classmethod
    def _one_ruleset(cls, v: object) -> Ruleset:
        return Ruleset.FIVE_E  # older worlds named a base ruleset that no longer exists
    addons: list[AddOn] = Field(
        default_factory=list, description="Add-on rulesets on top of the base ruleset"
    )
    npcs_per_settlement: int | None = Field(
        None, ge=1, le=8, description="Named people per town; empty = by size (village 2 ... capital 8)"
    )
    notes: str = Field("", max_length=2000, description="Anything else the world must include or avoid")
    seed: int | None = Field(None, description="Map seed; random if empty")
    world_pace: Literal["still", "slow", "normal", "fast"] = Field(
        "normal", description="How much happens in the world each time the player rests"
    )
    skills: Literal["standard", "generated"] = Field(
        "standard", description="The standard twelve skills, or names the AI writes for this world"
    )
    skill_pace: float = Field(1.0, ge=0.25, le=10.0, description="Multiplies the XP every skill action gives")
    continents: int = Field(
        1, ge=1, le=6, description="How many continents; the first is built now, the rest in the background during play"
    )
    endgame_continents: int = Field(
        0, ge=0, le=2,
        description="How many of the continents (the last ones) are Endgame: levels 101-150, past the hero cap, "
        "needing more card power (app/play/tiers.py)",
    )
    second_opinion: bool = Field(
        False,
        description="Free rein: after the game's checks pass, the DM model reviews the world's numbers too",
    )
    invented_statuses: bool = Field(
        True,
        description="The AI invents this world's own statuses (poisons, curses, blessings) from the game's kit of "
        "parts; off keeps the game's own nine",
    )
    review_steps: bool = Field(
        False, description="Pause after each world-building step so the player can look it over, edit or redo it"
    )
    fog_sharing: Literal["party_guild", "everyone"] = Field(
        "party_guild",
        description="Who shares the map a hero uncovers: their party and guild, or every hero in the world",
    )
    offscreen_fall: bool = Field(
        False, description="Towns can be destroyed and named people can die while the player is away"
    )

    def has(self, addon: str) -> bool:
        """Whether an add-on ruleset is on (and built) in this world."""
        return addon in self.addons and bool(ADDONS.get(addon, {}).get("ready"))

    @property
    def counts(self) -> dict[str, int]:
        return {
            **scale.counts(self.world_size, self.race_count, self.faction_count),
            "classes": CLASS_COUNTS[self.ruleset],
        }
