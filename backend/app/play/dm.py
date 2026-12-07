"""The AI Dungeon Master: what it is told each turn, and what it must answer.

The DM writes the story. It never rolls dice, sets hit points, or hands out items: when
an outcome is uncertain it asks for a check and the engine rolls it; when a fight starts
it names the enemies and picks a threat tier, and the combat code does the rest.

Context is kept small for an 8K-token local model: rules, a world brief, where the
party is and who lives there, the character, a rolling summary of older events, and the
last few messages word for word.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.domain import ClampedInt
from app.llm.structured import LLMService
from app.rules.character import ABILITIES, SKILLS
from app.rules.items import BASES, describe_stats
from app.storage.world_store import WorldStore
from app.worldgen.hexmap import hex_distance
from app.worldgen.schemas import LooseEnum, Short, Text

RECENT_MESSAGES = 10  # kept word for word in the prompt
SUMMARIZE_AFTER = (
    18  # unsummarized messages before older ones are folded into the summary
)
MESSAGE_CHARS = 900
ABILITY_NAMES = {
    "STR": "strength", "DEX": "dexterity", "CON": "constitution",
    "INT": "intelligence", "WIS": "wisdom", "CHA": "charisma",
}  # fmt: skip

# What a check can test: the 18 skills, or a plain ability.
CheckSkill = Enum(  # type: ignore[misc]
    "CheckSkill",
    {s.lower().replace(" ", "_"): s.lower().replace(" ", "_") for s in SKILLS}
    | {name: name for name in ABILITY_NAMES.values()},
    type=str,
)


def check_label(skill: str) -> str:
    """'sleight_of_hand' -> 'Sleight of Hand', 'strength' -> 'Strength'."""
    for s in SKILLS:
        if s.lower().replace(" ", "_") == skill:
            return s
    return skill.capitalize()


def check_modifier(sheet: dict[str, Any], skill: str) -> int:
    label = check_label(skill)
    if label in sheet.get("skills", {}):
        return int(sheet["skills"][label])
    for code, name in ABILITY_NAMES.items():
        if name == skill:
            return int(sheet["abilities"][code]["mod"])
    return 0


class RollMode(str, Enum):
    normal = "normal"
    advantage = "advantage"
    disadvantage = "disadvantage"


class Threat(str, Enum):
    minion = "minion"
    standard = "standard"
    elite = "elite"
    boss = "boss"


ItemBase = Enum("ItemBase", {b: b for b in BASES if BASES[b]["kind"] != "material"}, type=str)  # type: ignore[misc]


class FoundItem(BaseModel):
    name: Short = Field(
        description="Its name in the world, e.g. 'Grandmother's bone-handled knife'"
    )
    base: LooseEnum(ItemBase) = Field(
        description="The kind of item; the game sets its stats from this"
    )
    description: Text(300) = Field(
        description="One or two sentences: look, history, who made it"
    )


class RepChange(BaseModel):
    who: Short = Field(description="Name of an established person, faction or town")
    change: ClampedInt(-3, 3, "-3 outraged, -1 annoyed, +1 pleased, +3 deeply grateful")
    reason: Short = Field(description="What the player did, in a few words")


class CheckRequest(BaseModel):
    skill: LooseEnum(CheckSkill) = Field(
        description="The skill (or plain ability) being tested"
    )
    dc: ClampedInt(
        5, 25, "Difficulty: 5 very easy, 10 easy, 15 medium, 20 hard, 25 very hard"
    )
    reason: Short = Field(
        description="What the roll decides, e.g. 'climb the slick wall'"
    )
    mode: LooseEnum(RollMode) = Field(
        description="advantage if circumstances help, disadvantage if they hinder"
    )
    roller: Short = Field(
        "", description="With several player heroes: the name of the hero who makes the attempt; else empty"
    )


class EnemySpec(BaseModel):
    name: Short = Field(description="What the foe is, e.g. 'Bandit' or 'Ash wolf'")
    threat: LooseEnum(Threat) = Field(
        description="minion: weak; standard: a fair fight; elite: dangerous; boss: deadly"
    )
    count: ClampedInt(1, 6)
    description: Text(200)
    attack_name: Short = Field(description="How it attacks, e.g. 'a rusty sabre'")
    ranged: bool


class QuestSize(str, Enum):
    small = "small"
    medium = "medium"
    large = "large"


class QuestOffer(BaseModel):
    title: Short = Field(description="A short name for the task, e.g. 'The drowned bell'")
    giver: Short = Field(description="Who asks: a named person, faction or town")
    summary: Text(300) = Field(description="One or two sentences: what they want and why")
    objectives: list[Short] = Field(
        min_length=1, max_length=3, description="1-3 concrete steps, in order"
    )
    size: LooseEnum(QuestSize) = Field(
        description="small: an errand; medium: a day or two of danger; large: a major undertaking"
    )
    where: Short = Field("", description="The town, place or region where the work is done, by name; empty if unsure")


class QuestOutcome(str, Enum):
    step_done = "step_done"
    completed = "completed"
    failed = "failed"


class QuestUpdate(BaseModel):
    quest: Short = Field(description="The title of an ACTIVE QUEST")
    step: ClampedInt(0, 3, "The number of the step finished in this scene, or 0")
    outcome: LooseEnum(QuestOutcome) = Field(
        description="step_done: one step finished; completed: the whole goal is done; failed: it can no longer be done"
    )


class NewPerson(BaseModel):
    name: Short
    role: Short = Field(description="What they are, e.g. 'ferryman' or 'cult deacon'")
    description: Text(240) = Field(description="One sentence: look and manner")


class DMTurn(BaseModel):
    narration: Text(2500) = Field(
        description="What happens next, in second person, 1-3 short paragraphs. End where the player decides."
    )
    needs_check: bool = Field(
        description="True only if the player's action has an uncertain outcome right now"
    )
    check: CheckRequest | None = Field(
        None, description="The check to roll when needs_check is true; otherwise null"
    )
    start_combat: bool = Field(description="True only if a fight breaks out right now")
    enemies: list[EnemySpec] = Field(
        max_length=4, description="Who fights; empty unless start_combat"
    )
    items_found: list[FoundItem] = Field(
        max_length=2,
        description="Items the player actually picks up or is handed in this scene. Usually empty. No gold.",
    )
    reputation: list[RepChange] = Field(
        max_length=3,
        description="People, factions or towns whose view of the player changed in this scene; usually empty",
    )
    names_used: list[Short] = Field(
        max_length=6,
        description="Established people, places and factions that appear in this narration",
    )
    new_people: list[NewPerson] = Field(
        default_factory=list,
        max_length=2,
        description="People given a name for the first time in this narration; usually empty",
    )
    quest_offer: QuestOffer | None = Field(
        None,
        description="Only when someone asks the player to take on a task in this scene; otherwise null",
    )
    quest_updates: list[QuestUpdate] = Field(
        default_factory=list,
        max_length=2,
        description="Progress on ACTIVE QUESTS made in this scene; usually empty",
    )
    suggestions: list[Short] = Field(
        max_length=3,
        description="2-3 short actions the player might take next, each a command that "
        "names who or what, e.g. 'Ask the ferryman about the fog'",
    )

    @model_validator(mode="after")
    def _check_when_needed(self) -> DMTurn:
        # Only the decision the engine will use is required: a check when one is asked for.
        if self.needs_check and self.check is None:
            raise ValueError(
                "needs_check is true, so check needs skill, dc, reason and mode"
            )
        if not self.needs_check:
            self.check = None
        return self


class CompanionReaction(BaseModel):
    who: Short = Field(description="The companion's name")
    says: Text(400) = Field(
        description="What the companion says or does in this scene, in their voice; empty if quiet"
    )
    approval: ClampedInt(
        -3, 3, "How this scene sits with them: -3 appalled, 0 indifferent, +3 delighted"
    )
    toward_other: ClampedInt(
        -3,
        3,
        "With other companions: how this scene changed their view of the next one listed (-3 furious, +3 warmer); else 0",
    ) = 0


class PartyTurn(DMTurn):
    """A DM turn when companions travel with the player."""

    companions: list[CompanionReaction] = Field(
        max_length=3,
        description="One reaction per companion, judged by their likes, dislikes, alignment and goal",
    )


class Outcome(BaseModel):
    """The DM's narration of something the code already decided (a roll result, a fight's end)."""

    narration: Text(2000)
    loot: list[FoundItem] = Field(
        max_length=2, description="Items worth taking from the fallen foes, if any"
    )
    reputation: list[RepChange] = Field(
        max_length=3,
        description="People, factions or towns whose view of the player changed; usually empty",
    )
    names_used: list[Short] = Field(max_length=6)
    new_people: list[NewPerson] = Field(
        default_factory=list,
        max_length=2,
        description="People given a name for the first time in this narration; usually empty",
    )
    quest_updates: list[QuestUpdate] = Field(
        default_factory=list,
        max_length=2,
        description="Progress on ACTIVE QUESTS made in this scene; usually empty",
    )
    suggestions: list[Short] = Field(
        max_length=3,
        description="2-3 short actions the player might take next, each a command that "
        "names who or what, e.g. 'Ask the ferryman about the fog'",
    )


class PartyOutcome(Outcome):
    companions: list[CompanionReaction] = Field(max_length=3)


class Scene(BaseModel):
    """Narration of something the game already set up, such as an ambush."""

    narration: Text(1500) = Field(
        description="1-2 short paragraphs, second person. End as the action begins."
    )
    names_used: list[Short] = Field(max_length=6)


class RoundLine(BaseModel):
    """A fight's round, summed up (the game already settled every blow)."""

    narration: Text(400) = Field(description="One or two vivid sentences, second person, no numbers")


class Aftermath(BaseModel):
    """After a fight: the game has already settled XP, gold and loot."""

    narration: Text(1200) = Field(
        description="One short paragraph: the scene after the fight, and one telling detail, clue or consequence"
    )
    reputation: list[RepChange] = Field(
        max_length=2,
        description="People, factions or towns whose view of the player changed; usually empty",
    )
    names_used: list[Short] = Field(max_length=6)
    quest_updates: list[QuestUpdate] = Field(
        default_factory=list,
        max_length=2,
        description="Progress on ACTIVE QUESTS this fight made; usually empty",
    )


class PartyAftermath(Aftermath):
    companions: list[CompanionReaction] = Field(max_length=3)


class CampScene(BaseModel):
    """A quiet talk at camp during a long rest."""

    narration: Text(1500) = Field(
        description="1-2 short paragraphs, second person: the camp, and what the companion says. "
        "End with them waiting for the player's answer."
    )
    companions: list[CompanionReaction] = Field(max_length=3)


class ShopSpecials(BaseModel):
    items: list[FoundItem] = Field(
        min_length=1,
        max_length=3,
        description="Unusual wares, each with a name and story",
    )


class StorySummary(BaseModel):
    summary: Text(2200) = Field(
        description="The story so far: key events, promises, enemies, clues, in past tense"
    )


# ---- context -----------------------------------------------------------------

RULESET_NOTES = {
    "5e_like": "Ask for checks like a fifth-edition DM: whenever success is uncertain and failure matters.",
    "homebrew": "Ask for checks when success is uncertain and failure matters; keep rules light.",
    "narrative": "Favour story over rules: ask for a check only at dramatic moments with real stakes.",
}


def system_prompt(store: WorldStore) -> str:
    settings = store.get_meta("settings") or {}
    ov = store.get_meta("overview") or {}
    ruleset = settings.get("ruleset", "5e_like")
    return (
        "You are the Dungeon Master of a solo tabletop roleplaying game. Write vivid, concrete, second-person "
        "narration that reacts to what the player does and keeps the world consistent with the facts given. "
        "Play every non-player character with their own wants and voice; reveal secrets only when earned.\n"
        "RULES YOU MUST FOLLOW:\n"
        "- Never decide the result of an uncertain action yourself. Set needs_check and describe the attempt, "
        "stopping before the outcome. The game rolls the dice.\n"
        "- Never roll dice, state hit points, deal damage numbers, or hand out gold. The game does that.\n"
        "- List an item in items_found only when the player really takes or is given it; pick the closest kind and "
        "the game sets its stats. Shops and prices are run by the game: describe them, don't name prices.\n"
        "- When the player's deeds change how a person, faction or town sees them, list it in reputation. Respect the "
        "STANDING notes: people who dislike the player act like it. WORLD NEWS happened off-screen: people may "
        "mention it, and it stays true (the dead stay dead, a ruined town stays ruined).\n"
        "- When someone asks the player to take on a task, fill quest_offer; the player accepts or declines in their "
        "quest log, and the game sets the reward. Report progress on ACTIVE QUESTS in quest_updates, by step number; "
        "mark a quest completed only when its goal is truly done.\n"
        "- When you give someone a name for the first time, list them in new_people so the player's codex remembers them.\n"
        "- Start combat only when someone actually attacks. Name the foes and pick a threat tier; the game runs the fight.\n"
        "- Never speak or act for the player character beyond what they said they do.\n"
        "- Keep it short: 1-3 paragraphs. End at a point where the player can act.\n"
        f"- {RULESET_NOTES.get(ruleset, RULESET_NOTES['5e_like'])}\n"
        f"Content rating: {settings.get('content_rating', 'teen')}. Reply with one JSON object matching the schema.\n\n"
        f"WORLD: {ov.get('name', 'Unnamed')} - {ov.get('tagline', '')}\n"
        f"Genre {settings.get('genre', 'fantasy')}, tone {settings.get('tone', '')}, magic {settings.get('magic_level', '')}, "
        f"technology {settings.get('tech_level', '')}.\n{(ov.get('premise') or '')[:700]}"
    )


def _entity_at(
    store: WorldStore, hex_: list[int] | tuple[int, int] | None
) -> dict[str, Any] | None:
    if not hex_:
        return None
    for kind in ("settlement", "poi"):
        for e in store.list_entities(kind):
            if e["data"].get("hex") == list(hex_):
                return e
    return None


def _region_of(store: WorldStore, hex_: list[int] | None) -> dict[str, Any] | None:
    if not hex_:
        return None
    hexes = store.load_map()["hexes"]
    cell = next((h for h in hexes if h["col"] == hex_[0] and h["row"] == hex_[1]), None)
    if cell and cell["region_id"]:
        return store.get_entity(cell["region_id"])
    return None


def location_brief(store: WorldStore, hex_: list[int] | None) -> str:
    """Where the party is, who is around, and what lies nearby."""
    parts = []
    region = _region_of(store, hex_)
    place = _entity_at(store, hex_)
    if place:
        d = place["data"]
        label = d.get("kind", place["kind"])
        parts.append(
            f"CURRENT LOCATION: {place['name']} ({label}). {d.get('description', '')[:700]}"
        )
        if d.get("notable_places"):
            parts.append("Notable places: " + ", ".join(d["notable_places"]))
        if place["kind"] == "poi" and d.get("rumor"):
            parts.append(f"Rumor: {d['rumor']}")
        if place["kind"] == "poi":
            parts.append(f"Danger {d.get('danger_level', 2)}/5.")
    else:
        parts.append("CURRENT LOCATION: the open country, away from any settlement.")
    if region:
        rd = region["data"]
        parts.append(
            f"REGION: {region['name']} ({rd.get('biome')}, danger {rd.get('danger_level')}/5). "
            f"{rd.get('description', '')[:400]}"
        )
    if place and place["kind"] == "settlement":
        npcs = [
            n
            for n in store.list_entities("npc")
            if n["data"].get("settlement_id") == place["id"] and n["data"].get("status") != "dead"
        ][:6]
        if npcs:
            lines = []
            for n in npcs:
                d = n["data"]
                line = f"- {n['name']}, {d.get('occupation', '')}: {d.get('personality', '')[:160]}"
                if d.get("wants"):
                    line += f" Wants: {d['wants'][:140]}"
                if d.get("secret"):
                    line += f" SECRET (DM only): {d['secret'][:140]}"
                lines.append(line)
            parts.append("PEOPLE HERE:\n" + "\n".join(lines))
    from app.play.reputation import (
        local_brief,
    )  # reputation uses the store only; avoids a cycle

    settlement = place if place and place["kind"] == "settlement" else None
    local_npcs = [
        n["id"]
        for n in store.list_entities("npc")
        if settlement and n["data"].get("settlement_id") == settlement["id"]
    ]
    standing = local_brief(store, settlement, local_npcs)
    if standing:
        parts.append(standing)
    from app.play.world import brief as world_brief

    news = world_brief(store, settlement)
    if news:
        parts.append(news)
    if hex_:
        near = []
        for kind in ("settlement", "poi"):
            for e in store.list_entities(kind):
                h = e["data"].get("hex")
                if h and h != list(hex_):
                    dist = hex_distance(tuple(h), tuple(hex_))
                    if dist <= 5:
                        near.append(
                            (
                                dist,
                                f"{e['name']} ({e['data'].get('kind', kind)}, {dist} hexes away)",
                            )
                        )
        if near:
            parts.append("NEARBY: " + "; ".join(t for _, t in sorted(near)[:5]))
    return "\n".join(parts)


def character_brief(c: dict[str, Any]) -> str:
    abil = ", ".join(f"{a} {c['abilities'][a]['score']}" for a in ABILITIES)
    trained = ", ".join(c.get("skill_proficiencies", []))
    feats = "; ".join(f["name"] for f in c.get("features", []))
    powers = "; ".join(p["name"] for p in c.get("powers", []))
    if powers:
        feats += f". Spells and abilities: {powers}"
    return (
        f"PLAYER CHARACTER: {c['name']} ({c.get('pronouns') or 'they/them'}), level {c.get('level', 1)} "
        f"{c['race']['name']} {c['class']['name']}{' (' + c['subclass']['name'] + ')' if c.get('subclass') else ''}, {c.get('alignment', '')}. HP {c['hp']}/{c['max_hp']}, "
        f"AC {c['armor_class']}, {c.get('gold', 0)} gold. {abil}. Trained in: {trained}. Features: {feats}.\n"
        f"{gear_brief(c)}\n"
        f"Personality: {(c.get('personality') or '')[:240]}\nBackstory: {(c.get('backstory') or '')[:400]}"
    )


def gear_brief(c: dict[str, Any]) -> str:
    inv = c.get("inventory", [])
    worn = [f"{i['name']} ({describe_stats(i)})" for i in inv if i["equipped"]]
    pack = [
        f"{i['name']}" + (f" x{i['qty']}" if i["qty"] > 1 else "")
        for i in inv
        if not i["equipped"]
    ]
    return f"Equipped: {', '.join(worn) or 'nothing'}. Pack: {', '.join(pack[:12]) or 'empty'}."


def _message_line(m: dict[str, Any]) -> str:
    who = {"player": "PLAYER", "dm": "DM", "roll": "ROLL", "combat": "COMBAT", "chat": "TABLE TALK"}.get(
        m["kind"], "GAME"
    )
    name = (m.get("data") or {}).get("name")
    if name and m["kind"] in ("player", "chat"):
        who = f"{who} ({name})"
    return f"{who}: {m['text'][:MESSAGE_CHARS]}"


def fellow_heroes(store: WorldStore, character: dict[str, Any]) -> list[dict[str, Any]]:
    """Other players' heroes in this adventure's party (the acting hero left out)."""
    from app.play.parties import players
    from app.storage.world_store import ADVENTURE

    out = []
    for hero_id in players(store, ADVENTURE.get()):
        if hero_id != character.get("id"):
            hero = store.get_character(hero_id)
            if hero:
                out.append(hero)
    return out


GROUP_NOTE = (
    "GROUP GAME: several players are at this table, each playing their own hero, all in this scene. "
    "Write to them together (\"you\" is all of them; use names to tell them apart), answer every hero's "
    "action, and never decide what any hero says or does beyond their own words. When a check is needed, "
    "put the name of the hero who attempts it in check.roller."
)


def fellow_brief(c: dict[str, Any]) -> str:
    return character_brief(c).replace("PLAYER CHARACTER:", "ANOTHER PLAYER'S HERO:", 1)


def build_messages(
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
    companions: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    summary = store.get_meta("summary") or {}
    after = int(summary.get("upto_id", 0))
    recent = store.list_messages(after_id=after, limit=RECENT_MESSAGES)
    from app.play import clock as clk

    now = clk.read(store)
    fellows = fellow_heroes(store, character)
    hooks = (store.get_meta("opening") or {}).get("hooks", [])
    hook_text = "; ".join(h["title"] for h in hooks)
    context = "\n\n".join(
        x
        for x in [
            f"DAY {now['day']}, {now['part']} ({now['time']})."
            + (f" Open leads: {hook_text}" if hook_text else ""),
            location_brief(store, hex_),
            GROUP_NOTE if fellows else "",
            character_brief(character),
            *[fellow_brief(f) for f in fellows],
            quest_brief(store),
            *[companion_text(c, companions) for c in companions or []],
            f"STORY SO FAR:\n{summary['text']}" if summary.get("text") else "",
            "RECENT EVENTS:\n" + "\n".join(_message_line(m) for m in recent)
            if recent
            else "",
        ]
        if x
    )
    return [
        {"role": "system", "content": system_prompt(store)},
        {"role": "user", "content": f"{context}\n\nNOW:\n{task}"},
    ]


def quest_brief(store: WorldStore) -> str:
    from app.play.quests import brief  # quests.py imports this module

    return brief(store)


def companion_text(c: dict[str, Any], party: list[dict[str, Any]] | None = None) -> str:
    from app.play.companion import companion_brief  # companion.py imports this module

    others = [o for o in party or [] if o["id"] != c["id"]]
    return (
        companion_brief(c, others)
        + "\nVoice them in the narration when it fits, and give their reaction in 'companions'."
    )


async def dm_turn(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
    companions: list[dict[str, Any]] | None = None,
) -> DMTurn:
    schema = PartyTurn if companions else DMTurn
    return await llm.generate_json(
        "dm", schema, build_messages(store, character, hex_, task, companions)
    )


async def dm_outcome(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
    companions: list[dict[str, Any]] | None = None,
) -> Outcome:
    schema = PartyOutcome if companions else Outcome
    return await llm.generate_json(
        "dm", schema, build_messages(store, character, hex_, task, companions)
    )


async def dm_scene(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
) -> Scene:
    return await llm.generate_json(
        "dm", Scene, build_messages(store, character, hex_, task, None)
    )


async def dm_round(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
) -> RoundLine:
    return await llm.generate_json("dm", RoundLine, build_messages(store, character, hex_, task, None))


async def dm_aftermath(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
    companions: list[dict[str, Any]] | None = None,
) -> Aftermath:
    schema = PartyAftermath if companions else Aftermath
    return await llm.generate_json(
        "dm", schema, build_messages(store, character, hex_, task, companions)
    )


async def maybe_summarize(llm: LLMService, store: WorldStore) -> bool:
    """Fold older messages into the rolling summary once enough have piled up."""
    summary = store.get_meta("summary") or {}
    after = int(summary.get("upto_id", 0))
    pending = store.list_messages(after_id=after, limit=500)
    if len(pending) <= SUMMARIZE_AFTER:
        return False
    fold = pending[: len(pending) - RECENT_MESSAGES]
    log = "\n".join(_message_line(m)[:500] for m in fold)
    messages = [
        {
            "role": "system",
            "content": "You keep the campaign journal for a tabletop game. Write a compact, factual summary. "
            "Reply with one JSON object matching the schema.",
        },
        {
            "role": "user",
            "content": f"SUMMARY SO FAR:\n{summary.get('text') or '(none)'}\n\nNEW EVENTS:\n{log}\n\n"
            "TASK: Rewrite the summary to include the new events. Keep names, promises, debts, enemies, clues "
            "and unfinished business. Under 300 words.",
        },
    ]
    result = await llm.generate_json("dm", StorySummary, messages, temperature=0.3)
    store.set_meta("summary", {"text": result.summary, "upto_id": fold[-1]["id"]})
    return True


async def dm_camp(
    llm: LLMService,
    store: WorldStore,
    character: dict[str, Any],
    hex_: list[int] | None,
    task: str,
    companions: list[dict[str, Any]],
) -> CampScene:
    return await llm.generate_json(
        "dm", CampScene, build_messages(store, character, hex_, task, companions)
    )
