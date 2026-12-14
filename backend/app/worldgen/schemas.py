"""What the LLM must return at each world-building step.

Each model is sent to LM Studio as a JSON schema. Field descriptions double as
instructions to the model. Numbers are clamped by code, enums keep answers on the
game's vocabulary, and names that point at other things (a settlement's region, an NPC's
race) are matched up afterwards by the pipeline.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.domain import Ability, Alignment, ClampedInt

_ALIGN_ABBR = {
    "lg": "lawful good", "ng": "neutral good", "cg": "chaotic good",
    "ln": "lawful neutral", "n": "true neutral", "neutral": "true neutral", "tn": "true neutral",
    "cn": "chaotic neutral", "le": "lawful evil", "ne": "neutral evil", "ce": "chaotic evil",
}  # fmt: skip


def _norm_alignment(v):
    if isinstance(v, str):
        s = " ".join(v.lower().replace("-", " ").replace("_", " ").split())
        return _ALIGN_ABBR.get(s, s)
    return v


def _norm_enum_text(v):
    return (
        v.strip().lower().replace(" ", "_").replace("-", "_")
        if isinstance(v, str)
        else v
    )


AlignmentField = Annotated[Alignment, BeforeValidator(_norm_alignment)]


def LooseEnum(enum: type[Enum]):  # noqa: N802 - type factory
    return Annotated[enum, BeforeValidator(_norm_enum_text)]


def LooseEnumExact(enum: type[Enum]):  # noqa: N802 - type factory
    """An enum whose values keep their own spelling (dots, case): only spaces are trimmed."""
    return Annotated[enum, BeforeValidator(lambda v: v.strip() if isinstance(v, str) else v)]


def Text(limit: int):  # noqa: N802 - type factory
    """A string trimmed to ``limit`` characters.

    Length limits are enforced here by trimming instead of in the JSON schema: long
    maxLength rules make llama.cpp's grammar slow to build, and an over-long description
    isn't worth a retry.
    """

    def _trim(v):
        if isinstance(v, str):
            v = v.strip()
            if len(v) <= limit:
                return v
            head = v[:limit]
            # End on a full sentence when one ends in the second half of the limit.
            end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "), head.rfind(".\n"))
            if end >= limit // 2:
                return head[: end + 1]
            return v[: limit - 1].rstrip() + "…"
        return v

    return Annotated[str, BeforeValidator(_trim)]


Short = Text(120)
Para = Text(1500)


# ---- step 1: overview -------------------------------------------------------


class HistoryEra(BaseModel):
    name: Short
    summary: Para = Field(description="2-4 sentences on what happened in this era")


class Deity(BaseModel):
    name: Short
    domain: Short = Field(
        description="What the deity rules over, e.g. 'storms and the sea'"
    )
    alignment: AlignmentField
    description: Para


class WorldOverview(BaseModel):
    name: Short = Field(description="The world's name")
    tagline: Short = Field(description="One evocative line that sums up the world")
    premise: Text(2500) = Field(
        description="2-3 paragraphs: what the world is like now and the central tension"
    )
    themes: list[Short] = Field(min_length=2, max_length=5)
    history: list[HistoryEra] = Field(
        min_length=3, max_length=5, description="Oldest era first"
    )
    pantheon: list[Deity] = Field(
        min_length=0, max_length=12, description="Gods and great powers, as many as the task asks; empty if none"
    )
    calendar_note: Short = Field(
        description="How people count years, e.g. 'Year 412 of the Ember Crown'"
    )


# ---- step 2: races ---------------------------------------------------------


class Size(str, Enum):
    small = "small"
    medium = "medium"
    large = "large"


class AbilityBonus(BaseModel):
    ability: Ability
    bonus: ClampedInt(-2, 2)


class Trait(BaseModel):
    name: Short
    description: Text(400)


class Feature(BaseModel):
    """A class feature, kept to one line: the class's abilities carry the detail."""

    name: Short
    description: Text(200) = Field(description="One sentence, under 120 characters: what it lets them do")


class Race(BaseModel):
    """A people. The model invents who they are; the game turns the choices below into
    numbers with a tested template (see app/rules/templates.py)."""

    name: Short
    description: Para
    appearance: Text(500)
    culture: Text(600)
    homeland: Short = Field(description="Where most of them live, in a few words")
    size: LooseEnum(Size)
    lifespan_years: ClampedInt(20, 2000)
    best_ability: Ability = Field(description="What this people is most gifted in (+2)")
    second_ability: Ability = Field(
        description="A lesser gift (+1); a different ability"
    )
    traits: list[Trait] = Field(min_length=1, max_length=3)
    typical_alignment: AlignmentField
    playable: bool = Field(description="Can the player choose this race?")
    sample_names: list[Short] = Field(
        default_factory=list,
        max_length=4,
        description="3-4 typical personal names; the game makes more in the same style",
    )


class RaceList(BaseModel):
    races: list[Race] = Field(min_length=1, max_length=40)


# ---- step 3: classes -------------------------------------------------------


class ClassRole(str, Enum):
    martial = "martial"
    caster = "caster"
    skirmisher = "skirmisher"
    support = "support"
    hybrid = "hybrid"


class ArmorTraining(str, Enum):
    none = "none"
    light = "light"
    medium = "medium"
    heavy = "heavy"


class CharClass(BaseModel):
    """A class. The model invents its flavour; its role and key ability pick a tested
    template for hit die, saves and armor (see app/rules/templates.py)."""

    name: Short
    description: Para
    role: LooseEnum(ClassRole) = Field(
        description="martial: armored fighter; skirmisher: quick and sly; caster: magic first; "
        "support: healer or leader; hybrid: weapons and magic together"
    )
    key_ability: Ability = Field(description="The ability the class relies on most")
    uses_magic: bool
    magic_source: Short = Field(
        default="",  # models leave it out for classes without magic
        description="Where their power comes from; empty if no magic",
    )
    resource_name: Short = Field(
        default="",
        description="One or two words for the inner reserve their combat techniques draw on "
        "(like Grit, Ki or Fury); empty for pure spellcasters",
    )
    features: list[Feature] = Field(
        min_length=2,
        max_length=3,
        description="2-3 signature features gained at levels 1-3",
    )
    gimmick: Short = Field(
        default="",  # code picks one when it's missing, unknown or another class's
        description="Its deck gimmick: one id from the gimmick list, a different one for every class",
    )
    gimmick_word: Short = Field(
        default="",
        description="One word this class uses for its gimmick's resource, fitting the world (else empty)",
    )

    @model_validator(mode="before")
    @classmethod
    def _three_features(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("features"), list):
            return {**data, "features": data["features"][:3]}  # a fourth isn't worth a retry
        return data


class ClassList(BaseModel):
    classes: list[CharClass] = Field(min_length=1, max_length=40)


# ---- step 4: regions -------------------------------------------------------


class Biome(str, Enum):
    plains = "plains"
    forest = "forest"
    hills = "hills"
    mountains = "mountains"
    desert = "desert"
    swamp = "swamp"
    tundra = "tundra"
    jungle = "jungle"
    coast = "coast"
    badlands = "badlands"


class Compass(str, Enum):
    north = "north"
    northeast = "northeast"
    east = "east"
    southeast = "southeast"
    south = "south"
    southwest = "southwest"
    west = "west"
    northwest = "northwest"
    center = "center"


class FoeThreat(str, Enum):
    minion = "minion"
    standard = "standard"
    elite = "elite"
    boss = "boss"


class RegionFoe(BaseModel):
    """Who may attack travellers here. The game picks from these and sets the numbers."""

    name: Short = Field(description="What it is, e.g. 'Ash wolf' or 'Salt-road bandit'")
    threat: LooseEnum(FoeThreat) = Field(
        description="minion: weak, comes in packs; standard: a fair fight; elite: dangerous; boss: deadly"
    )
    attack_name: Short = Field(description="How it attacks, e.g. 'snapping jaws'")
    ranged: bool
    description: Text(200)


class Region(BaseModel):
    name: Short
    biome: LooseEnum(Biome)
    location: LooseEnum(Compass) = Field(
        Compass.center, description="Rough place on the continent map (the game places regions itself)"
    )
    description: Para
    danger_level: ClampedInt(1, 5, "1 = safe farmland, 5 = deadly wilds")
    # The continent's foes are made as one pool later (app/worldgen/nature.py) and each
    # region draws its own from it; a region can still carry its own, as older drafts did.
    foes: list[RegionFoe] = Field(default_factory=list, max_length=12, description="Leave empty")


class RegionList(BaseModel):
    regions: list[Region] = Field(min_length=1, max_length=40)


# ---- step 5: factions ------------------------------------------------------


class FactionKind(str, Enum):
    kingdom = "kingdom"
    guild = "guild"
    cult = "cult"
    religious_order = "religious_order"
    tribe = "tribe"
    company = "company"
    secret_society = "secret_society"
    military = "military"
    other = "other"


class Attitude(str, Enum):
    hostile = "hostile"
    wary = "wary"
    neutral = "neutral"
    friendly = "friendly"


class Reach(str, Enum):
    local = "local"
    regional = "regional"
    great = "great"
    empire = "empire"


class Faction(BaseModel):
    name: Short
    kind: LooseEnum(FactionKind)
    reach: LooseEnum(Reach) = Field(
        Reach.regional,
        description="How much land it holds: local (a valley or a city), regional (a few regions), "
        "great (a kingdom's worth), empire (a large share of the continent)",
    )
    description: Para
    goals: list[Short] = Field(min_length=1, max_length=3)
    alignment: AlignmentField
    home_region: Short = Field(description="Name of one of the listed regions")
    leader_name: Short
    leader_title: Short
    attitude_to_outsiders: LooseEnum(Attitude)
    rivals: list[Short] = Field(
        max_length=3, description="Names of other factions they oppose"
    )


class FactionList(BaseModel):
    factions: list[Faction] = Field(min_length=1, max_length=40)


# ---- step 6: settlements ---------------------------------------------------


class SettlementKind(str, Enum):
    hamlet = "hamlet"
    village = "village"
    town = "town"
    city = "city"
    fortress = "fortress"
    outpost = "outpost"


class Settlement(BaseModel):
    name: Short
    kind: LooseEnum(SettlementKind)
    region: Short = Field(description="Name of the region it's in")
    ruling_faction: Short = Field(description="Name of the faction in charge, or empty")
    description: Para
    notable_places: list[Short] = Field(
        default_factory=list, max_length=4, description="Inns, temples, markets..."
    )
    main_races: list[Short] = Field(
        min_length=1, max_length=3, description="Names of races living there"
    )


class SettlementList(BaseModel):
    settlements: list[Settlement] = Field(min_length=1, max_length=200)


# ---- step 7: points of interest -------------------------------------------


class PoiKind(str, Enum):
    ruin = "ruin"
    dungeon = "dungeon"
    shrine = "shrine"
    cave = "cave"
    landmark = "landmark"
    lair = "lair"
    battlefield = "battlefield"
    tower = "tower"


class PointOfInterest(BaseModel):
    name: Short
    kind: LooseEnum(PoiKind)
    region: Short = Field(description="Name of the region it's in")
    description: Para
    danger_level: ClampedInt(1, 5)
    rumor: Text(300) = Field(description="What locals whisper about it")


class PointList(BaseModel):
    points: list[PointOfInterest] = Field(min_length=1, max_length=200)


class SiteName(BaseModel):
    name: Short = Field(description="A short name, e.g. 'Hobb's Mill' or 'The Weeping Stone'")
    description: Text(240) = Field("", description="One sentence: what a traveller finds there")


class SiteNames(BaseModel):
    """Names for the small places between towns and ruins."""

    sites: list[SiteName] = Field(description="One per place listed, in the same order")


# ---- step 8: NPCs ------------------------------------------------------------


class NPC(BaseModel):
    name: Short
    race: Short = Field(description="Name of one of the world's races")
    occupation: Short
    settlement: Short = Field(description="Name of the settlement they live in")
    faction: Short = Field("", description="Name of their faction, or empty")
    alignment: AlignmentField
    personality: Text(400)
    appearance: Text(300)
    wants: Text(300) = Field("", description="What they want right now")
    secret: Text(300) = Field("", description="Something the player doesn't know yet")


class NPCList(BaseModel):
    npcs: list[NPC] = Field(min_length=1, max_length=20)


# ---- step 9: opening ---------------------------------------------------------


class Hook(BaseModel):
    title: Short
    summary: Text(500)
    action: Short = Field(
        "",
        description="What the player could do to start it, as a short command, "
        "e.g. 'Ask the innkeeper about the missing caravan'",
    )


class Legend(BaseModel):
    title: Short
    text: Para


class GodList(BaseModel):
    """A new continent's own gods or powers."""

    gods: list[Deity] = Field(min_length=1, max_length=5, description="2-4 gods or powers worshipped there")


class LegendList(BaseModel):
    """A new continent's own legends: myths and tales its folk tell."""

    legends: list[Legend] = Field(min_length=1, max_length=6, description="3-5 legends")


class Opening(BaseModel):
    starting_settlement: Short = Field(
        description="Name of the settlement where the adventure begins"
    )
    title: Short
    narration: Text(3000) = Field(
        description="Second-person intro read to the player, 2-4 paragraphs"
    )
    hooks: list[Hook] = Field(
        min_length=2, max_length=4, description="Adventure leads the player can follow"
    )
    legends: list[Legend] = Field(
        min_length=1, max_length=4, description="Myths and tales common folk tell"
    )


# ---- skills -------------------------------------------------------------------------


def _six(description: str):
    return Field(min_length=6, max_length=6, description=description)


class MaterialList(BaseModel):
    """The world's materials for its skills, six tiers each, from common to legendary."""

    metals: list[Short] = _six("Six metals or ores, commonest first, e.g. 'Copper' ... 'Starsteel'")
    woods: list[Short] = _six("Six woods, commonest first, e.g. 'Pine' ... 'Moonbark'")
    fish: list[Short] = _six("Six fish or catches, commonest first")
    herbs: list[Short] = _six("Six herbs or plants used in medicine and magic, commonest first")
    beasts: list[Short] = _six("Six game animals hunted for hides, commonest first, ending with something dangerous")
    coin: Short = Field("gold", description="What people call their money, one or two words in the plural, e.g. 'crowns' or 'salt marks'")


class LocalMaterials(BaseModel):
    """A new continent's own metals, woods and fish: one for each of the world's six tiers."""

    metals: list[Short] = _six("Six metals or ores found only on this continent, one per tier, commonest first")
    woods: list[Short] = _six("Six woods found only on this continent, one per tier, commonest first")
    fish: list[Short] = _six("Six fish or catches found only on this continent's waters, one per tier, commonest first")


class LocalSkill(str, Enum):
    smithing = "smithing"
    woodworking = "woodworking"


class LocalPassive(str, Enum):
    ward_start = "ward_start"
    might_start = "might_start"
    guard_first = "guard_first"
    draw_first = "draw_first"


class LocalRecipe(BaseModel):
    name: Short = Field(description="The made item's own name, e.g. 'Tidewrought Blade'")
    skill: LocalSkill = Field(description="smithing (metal gear) or woodworking (bows, staves, spears, shields)")
    base: Short = Field(description="What it is: one of the item types listed in the task")
    tier: int = Field(3, ge=1, le=6, description="Which tier of this continent's material it is made from, 1-6")
    passive: LocalPassive = Field(
        description="Its gift in a fight: ward_start (starts with Ward), might_start (starts with Might), "
        "guard_first (extra Guard in round one) or draw_first (an extra card in round one)"
    )
    description: Para = Field(description="1-2 sentences: the craft tradition behind it")


class LocalRecipes(BaseModel):
    recipes: list[LocalRecipe] = Field(min_length=1, max_length=12, description="6-10 recipes")


class SkillSlot(str, Enum):
    mining = "mining"
    woodcutting = "woodcutting"
    fishing = "fishing"
    herbalism = "herbalism"
    hunting = "hunting"
    smithing = "smithing"
    cooking = "cooking"
    crafting = "crafting"
    alchemy = "alchemy"
    woodworking = "woodworking"
    agility = "agility"
    thieving = "thieving"


class WorldSkill(BaseModel):
    slot: SkillSlot = Field(description="Which standard skill this one takes the place of")
    name: Short = Field(
        default="",  # Gemma once wrote "text" twice instead; the standard name stands in
        description="Its name in this world, one or two words, e.g. 'Sand-sifting'",
    )
    text: Text(240) = Field(description="One sentence: what you do and where")

    @model_validator(mode="after")
    def _named(self) -> "WorldSkill":
        if not self.name:
            self.name = self.slot.value.capitalize()
        return self


class SkillNames(BaseModel):
    """The world's own names for its twelve skills."""

    skills: list[WorldSkill] = Field(min_length=12, max_length=12, description="One per standard skill, in the same order")


# ---- grind spots (named once; where they are is the code's) ----------------


class GrindName(BaseModel):
    name: Short = Field(description="The spot's name, 2-4 words, e.g. 'The Gnawed Hollow'")
    description: Text(240) = Field(description="One sentence: what the place is and why these foes keep coming back")


class GrindNames(BaseModel):
    """Names for the places where the same foes keep coming back."""

    spots: list[GrindName] = Field(description="One per spot listed, in the same order")


class BossName(BaseModel):
    name: Short = Field(description="The boss's name, 1-4 words, e.g. 'Grandmother Rot' or 'Vael the Unburied'")
    title: Short = Field("", description="Its title, 2-5 words, e.g. 'Queen of the Sunken Wood'")
    description: Text(320) = Field(description="One or two sentences: what it is and what its lair is like")
    attack_name: Short = Field("", description="Its signature attack, e.g. 'a tide of black water'")


class BossNames(BaseModel):
    """The great foes in their lairs: one per region, then the world bosses."""

    bosses: list[BossName] = Field(description="One per boss listed, in the same order")


class QuestRelicWords(BaseModel):
    name: Short = Field(description="The relic's name, e.g. 'The Lantern of Saint Ivo'")
    description: Short = Field(description="One sentence: what it looks like and what it is")
    legend: Short = Field("", description="One or two sentences: the legend told about it in the nearby town")
    guardian: Short = Field(description="Who or what guards it, a name, e.g. 'The Hollow Knight'")
    guardian_attack: Short = Field("", description="The guardian's attack, e.g. 'a rusted greatsword'")


class CurioWords(BaseModel):
    name: Short = Field(description="A small relic's name, e.g. 'Miller's Lucky Coin'")
    description: Short = Field(description="One short sentence about it")


class UberRelicWords(BaseModel):
    name: Short = Field(description="The great relic's name")
    description: Short = Field(description="One sentence: its look and story")


class RelicWords(BaseModel):
    """The world's relics: the game decides how many, where they are and what they do."""

    quest: list[QuestRelicWords] = Field(description="One per quest relic listed, in order")
    collection: list[CurioWords] = Field(description="One per curio listed, in order")
    uber: list[UberRelicWords] = Field(description="One per great relic listed, in order")


# ---- invented statuses (app/worldgen/statuses.py; the kit is app/play/cards/statuses.py) ----


class StatusPartKind(str, Enum):
    hurt = "hurt"
    mend = "mend"
    shield = "shield"
    weaker = "weaker"
    stronger = "stronger"
    fiercer = "fiercer"
    exposed = "exposed"
    sturdy = "sturdy"
    fewer_cards = "fewer_cards"
    more_cards = "more_cards"
    lose_turn = "lose_turn"
    short_reach = "short_reach"
    checks = "checks"


class StatusLike(str, Enum):
    poisoned = "poisoned"
    burning = "burning"
    frightened = "frightened"
    blinded = "blinded"
    prone = "prone"
    restrained = "restrained"
    stunned = "stunned"
    might = "might"


class TurnEdge(str, Enum):
    start = "start"
    end = "end"


class StatusStacking(str, Enum):
    add = "add"
    once = "once"
    max = "max"


class StatusFadeHow(str, Enum):
    one = "one"
    half = "half"
    all = "all"
    never = "never"


class StatusLinger(str, Enum):
    none = "none"
    short = "short"
    long = "long"


# Words models write for a part instead of the kit's own (often a status's name).
_PART_WORDS = {
    "poison": "hurt", "poisoned": "hurt", "burn": "hurt", "burning": "hurt", "bleed": "hurt", "damage": "hurt",
    "heal": "mend", "regen": "mend", "regenerate": "mend", "guard": "shield", "ward": "shield",
    "weak": "weaker", "weaken": "weaker", "strong": "stronger", "might": "stronger", "fierce": "fiercer",
    "vulnerable": "exposed", "expose": "exposed", "tough": "sturdy", "frightened": "fewer_cards",
    "stunned": "lose_turn", "stun": "lose_turn", "restrained": "short_reach", "restrain": "short_reach",
    "check": "checks",
}


def _part_word(v):
    v = _norm_enum_text(v)
    return _PART_WORDS.get(v, v) if isinstance(v, str) else v


def _like_from_parts(raw: dict) -> str:
    """The game status an invented one most likely stands in for, from what it does."""
    parts = {_part_word(p.get("part")) for p in raw.get("parts") or [] if isinstance(p, dict)}
    for part, like in (("lose_turn", "stunned"), ("short_reach", "restrained"), ("fewer_cards", "frightened"),
                       ("exposed", "prone"), ("hurt", "poisoned"), ("weaker", "blinded")):  # fmt: skip
        if part in parts:
            return like
    if parts & {"stronger", "fiercer", "mend", "shield", "sturdy", "more_cards"}:
        return "might"
    return "poisoned"


class StatusPart(BaseModel):
    # A part the kit doesn't know is kept as written here and dropped, with a note, by the
    # game's checks (app/play/cards/statuses.check), instead of failing the whole list.
    part: Annotated[str, BeforeValidator(_part_word)] = Field(
        json_schema_extra={"enum": [k.value for k in StatusPartKind]},
        description="hurt: lose HP equal to stacks each turn; mend: regain HP equal to stacks; shield: gain Guard "
        "equal to stacks; weaker/fiercer: its attacks deal pct% less/more; stronger: +stacks damage per attack; "
        "exposed/sturdy: takes pct% more/less attack damage; fewer_cards/more_cards: a hero draws n fewer/more; "
        "lose_turn: loses its next move (only for a stand-in for stunned); short_reach: can't hit the back row; "
        "checks: +n or -n to ability checks after the fight while it lingers"
    )
    when: LooseEnum(TurnEdge) = Field(TurnEdge.start, description="hurt only: at the start or end of its turn")
    pct: ClampedInt(10, 50, "weaker/fiercer/exposed/sturdy only: the percentage") = 25
    n: ClampedInt(-5, 5, "fewer_cards/more_cards (1-2) or checks (-5 to 5) only") = 1


class StatusFade(BaseModel):
    how: LooseEnum(StatusFadeHow) = Field(
        description="one: loses a stack each turn; half: halves each turn; all: ends after one turn; never: lasts the fight"
    )
    when: LooseEnum(TurnEdge) = Field(description="At the start or the end of its turn")


class InventedStatus(BaseModel):
    name: Short = Field(description="Its name in this world, 1-3 words, e.g. 'Rotblight', 'Saint's Grace'")
    word: Short = Field("", description="How the story says it: 'X is ___', e.g. 'rotting', 'graced'")
    like: LooseEnum(StatusLike) = Field(
        description="The game status it replaces in this world: foes and abilities that would inflict that one "
        "inflict this instead. might = a blessing that strengthens attacks; the rest are harmful"
    )
    flavor: Text(200) = Field("", description="One sentence: what it looks and feels like")
    tags: list[Short] = Field(default_factory=list, description="1-3 one-word kinds a cure can name, e.g. poison, curse, fire, mind")
    parts: list[StatusPart] = Field(description="1-3 parts from the kit; what it does in a fight")
    stacking: LooseEnum(StatusStacking) = Field(
        StatusStacking.add,
        description="add: more stacks pile up; once: never more than 1; max: a stronger dose replaces a weaker",
    )
    fades: StatusFade = Field(default_factory=lambda: StatusFade(how=StatusFadeHow.one, when=TurnEdge.end))
    linger: LooseEnum(StatusLinger) = Field(
        StatusLinger.none,
        description="none, or it stays on a hero after the fight until a short or long rest (use with a checks part)",
    )

    @model_validator(mode="before")
    @classmethod
    def _fill_in(cls, data):
        # Gemma (2026-12-10) left out "like" on some and "linger" on most.
        if isinstance(data, dict) and not data.get("like"):
            data = {**data, "like": _like_from_parts(data)}
        return data


class StatusList(BaseModel):
    """The world's own statuses, built from the game's kit of parts."""

    statuses: list[InventedStatus] = Field(max_length=15)


# ---- free rein: the world's rulebook (app/worldgen/freerein.py; app/rules/rulebook.py) ----

from app.rules.rulebook import SPEC as _RULE_SPEC  # noqa: E402

RuleKey = Enum("RuleKey", {k.replace(".", "_"): k for k in _RULE_SPEC}, type=str)


class RuleNumber(BaseModel):
    key: LooseEnumExact(RuleKey) = Field(description="Which number")
    value: float = Field(description="The world's value for it")


class Rulebook(BaseModel):
    """The curves this world's numbers come from."""

    idea: Text(400) = Field(description="Two sentences: how fights should feel in this world and why your numbers do that")
    numbers: list[RuleNumber] = Field(description="Every number in the list you were given, each once")


class SecondOpinion(BaseModel):
    verdict: LooseEnum(Enum("Verdict", {"fine": "fine", "adjust": "adjust"}, type=str)) = Field(
        description="fine: keep it; adjust: you suggest changes"
    )
    notes: Text(400) = Field(description="What you noticed, in one or two sentences")
    numbers: list[RuleNumber] = Field(description="Only the numbers you would change, with new values; empty if fine")


class ClassNumbers(BaseModel):
    name: Short = Field(description="The class's name, exactly as given")
    hit_die: int = Field(description="Hit die: 4, 6, 8, 10 or 12 (HP per level)")
    armor_training: LooseEnum(ArmorTraining)
    saving_throws: list[Ability] = Field(description="Exactly 2 different abilities it is trained to resist with")
    primary_abilities: list[Ability] = Field(description="1-2 abilities it relies on, its key ability first")
    pool_scale: float = Field(description="Its Focus pool compared with the standard: 0.5-1.5")


class AbilityBonusDraft(BaseModel):
    ability: Ability
    bonus: int = Field(description="-2 to +3")


class RaceNumbers(BaseModel):
    name: Short = Field(description="The people's name, exactly as given")
    ability_bonuses: list[AbilityBonusDraft] = Field(description="1-3 ability changes; together at most +4, at least +1")
    speed: int = Field(description="Walking speed in feet: 20-40")


class PeoplesNumbers(BaseModel):
    """Free rein: the numbers of this world's peoples and classes."""

    classes: list[ClassNumbers] = Field(description="One per class, every class")
    races: list[RaceNumbers] = Field(description="One per people, every people")


class FoeNumbers(BaseModel):
    name: Short = Field(description="The foe's name, exactly as given")
    hp: float = Field(description="Its HP against its threat's standard: 1 = standard, 0.5-2")
    hit: float = Field(description="Its blow against its threat's standard: 1 = standard, 0.5-2")
    traits: list[Short] = Field(default_factory=list, max_length=2, description="0-2 trait ids from the list, or none")


class FoeNumbersList(BaseModel):
    """Free rein: how tough and hard-hitting each of the world's foes is."""

    foes: list[FoeNumbers] = Field(description="One per foe listed")


# ---- flora and fauna (app/worldgen/nature.py) -------------------------------------------------


class Temperament(str, Enum):
    docile = "docile"
    wary = "wary"
    hostile = "hostile"


class Plant(BaseModel):
    name: Short = Field(description="Its name, 1-3 words")
    description: Text(240) = Field(description="One or two sentences: what it looks like and what people use it for")
    tier: ClampedInt(1, 6, "How rare and potent: 1 common weed, 6 legendary bloom")
    hazard: bool = Field(description="True if it stings, poisons or bewilders whoever gathers it carelessly")


def _threat_or_standard(v):
    v = _norm_enum_text(v)
    return v if v in {t.value for t in FoeThreat} else FoeThreat.standard.value


class Animal(BaseModel):
    name: Short = Field(description="Its name, 1-3 words")
    description: Text(240) = Field(description="One or two sentences: what it is and how people hunt it")
    tier: ClampedInt(1, 6, "How rare and prized its hide and meat are: 1 common, 6 legendary")
    temperament: LooseEnum(Temperament) = Field(description="docile, wary, or hostile (it attacks travellers)")
    # Models leave these out (or write "none") for docile and wary animals; a hostile one
    # without them fights as a standard foe with teeth and claws (see nature.settle).
    threat: Annotated[FoeThreat, BeforeValidator(_threat_or_standard)] = Field(
        default=FoeThreat.standard, description="If hostile: how dangerous in a fight"
    )
    attack_name: Short = Field(default="", description="How it fights, e.g. 'raking claws'")


class RegionNature(BaseModel):
    region: Short = Field(description="The region's name, exactly as given")
    plants: list[Plant] = Field(description="2-4 plants that grow there")
    animals: list[Animal] = Field(description="2-4 animals that live there")


class NatureList(BaseModel):
    """Every region's own plants and animals."""

    regions: list[RegionNature] = Field(description="One per region, every region")


# ---- the continent's pools of plants, animals and foes (app/worldgen/nature.py) ---------------


class PoolPlant(Plant):
    lands: list[LooseEnum(Biome)] = Field(min_length=1, max_length=3, description="1-3 kinds of land where it grows")


class PoolAnimal(Animal):
    lands: list[LooseEnum(Biome)] = Field(min_length=1, max_length=3, description="1-3 kinds of land where it lives")


class PoolFoe(RegionFoe):
    lands: list[LooseEnum(Biome)] = Field(min_length=1, max_length=3, description="1-3 kinds of land it haunts")
    danger: ClampedInt(1, 5, "How dangerous the lands it haunts are: 1 safe farmland ... 5 deadly wilds")


class PlantPool(BaseModel):
    plants: list[PoolPlant] = Field(min_length=1, max_length=200)


class AnimalPool(BaseModel):
    animals: list[PoolAnimal] = Field(min_length=1, max_length=200)


class FoePool(BaseModel):
    foes: list[PoolFoe] = Field(min_length=1, max_length=200)
