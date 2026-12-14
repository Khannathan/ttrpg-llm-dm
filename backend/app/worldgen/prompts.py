"""Prompt text for each world-building step.

Prompts stay short: the JSON schema (sent separately as ``response_format``) carries the
field-by-field instructions, and each step only gets a compact brief of what already
exists, so everything fits in an 8k context on a local model.
"""

from __future__ import annotations

from typing import Any

from app.domain import Ruleset
from app.worldgen.settings import WorldSettings

RATING_GUIDE = {
    "family": "Keep everything family friendly: peril and mystery, no gore, no cruelty in detail.",
    "teen": "Danger, death and dark themes are fine; avoid graphic gore and explicit content.",
    "mature": "Mature, dark themes are fine where they serve the story; avoid gratuitous detail.",
}

RULESET_GUIDE = {
    Ruleset.FIVE_E: "Rules are close to D&D 5th edition (d20, six abilities, levels, hit dice).",
}


def system_prompt(s: WorldSettings) -> str:
    return (
        "You are a master worldbuilder creating an original setting for a tabletop roleplaying game. "
        "Invent fresh names; do not reuse names from existing books, games or films. "
        "Be concrete and vivid, and keep every entry consistent with what is already established.\n"
        f"Genre: {s.genre}. Tone: {s.tone}. Magic: {s.magic_level}. Technology: {s.tech_level}.\n"
        f"{RULESET_GUIDE[s.ruleset]}\n{RATING_GUIDE[s.content_rating]}\n"
        "Reply with a single JSON object that matches the required schema, and nothing else."
    )


def with_guidance(task: str, guidance: str | None) -> str:
    """A step's task plus what the player asked for when they had it redone."""
    if not guidance or not guidance.strip():
        return task
    return f"{task}\n\nThe player reviewed an earlier draft of this step and asks: {guidance.strip()}"


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- (none yet)"


def brief(state: dict[str, Any], *, include: tuple[str, ...]) -> str:
    """Compact summary of what's been generated so far."""
    parts: list[str] = []
    ov = state.get("overview")
    if ov and "overview" in include:
        parts.append(f"WORLD: {ov['name']} - {ov['tagline']}\n{ov['premise'][:900]}")
        if ov.get("pantheon"):
            parts.append(
                "GODS:\n"
                + _bullets([f"{d['name']} ({d['domain']})" for d in ov["pantheon"]])
            )
    if state.get("races") and "races" in include:
        parts.append(
            "RACES:\n"
            + _bullets(
                [
                    f"{r['name']}: {r['description'][:120]}"
                    for r in state["races"]["races"]
                ]
            )
        )
    if state.get("classes") and "classes" in include:
        parts.append(
            "CLASSES:\n" + _bullets([c["name"] for c in state["classes"]["classes"]])
        )
    if state.get("regions") and "regions" in include:
        parts.append(
            "REGIONS:\n"
            + _bullets(
                [
                    f"{r['name']} ({r['biome']}, {r['location']}, danger {r['danger_level']})"
                    for r in state["regions"]["regions"]
                ]
            )
        )
    if state.get("factions") and "factions" in include:
        parts.append(
            "FACTIONS:\n"
            + _bullets(
                [
                    f"{f['name']} ({f['kind']}, based in {f['home_region']}): {f['goals'][0]}"
                    for f in state["factions"]["factions"]
                ]
            )
        )
    if state.get("settlements") and "settlements" in include:
        parts.append(
            "SETTLEMENTS:\n"
            + _bullets(
                [
                    f"{t['name']} ({t['kind']} in {t['region']})"
                    for t in state["settlements"]["settlements"]
                ]
            )
        )
    return "\n\n".join(parts)


def more(task: str, made: list[str], limit: int = 80) -> str:
    """A batch's task once part of the list exists: the model sees what's made and adds new,
    different entries with new names."""
    if not made:
        return task
    shown = made[-limit:]
    return (
        task
        + f"\n\nThis list is being made a few at a time; {len(made)} already exist:\n"
        + "\n".join(f"- {m}" for m in shown)
        + "\nMake only new ones, different from these, each with a new name."
    )


def overview_task(s: WorldSettings) -> str:
    extra = f"\nThe player also asks: {s.notes}" if s.notes else ""
    return (
        f'The player\'s pitch for the world:\n"{s.prompt}"{extra}\n\n'
        "Create the world's overview: its name, a tagline, the premise, 2-5 themes, 3-5 eras of history "
        f"(oldest first), its gods or great powers (about {GODS.get(s.world_size, 5)}; an empty list if the setting "
        "has none), and how years are counted. If the pitch leans on faith or the divine, let the pantheon "
        "include lesser powers too: demigods, saints, celestial or eldritch beings, rival and forbidden faiths."
    )


# How many gods and great powers a world's pantheon holds, by world size (a 4-god Epic
# world felt thin for a pitch all about faith).
GODS = {"small": 4, "medium": 5, "large": 6, "huge": 8, "epic": 10}


def races_task(s: WorldSettings, n: int) -> str:
    return (
        f"Create exactly {n} peoples (races or ancestries) for this world. Most should be playable. "
        "Give each a distinct culture, look and homeland, the abilities they are most gifted in, "
        "1-3 traits that matter in play, and 3-4 sample names in their style. The game sets the numbers."
    )


def classes_task(s: WorldSettings, n: int) -> str:
    return (
        f"Create exactly {n} adventurer classes that fit this world's magic ({s.magic_level}) and technology "
        f"({s.tech_level}). Cover different roles. Invent names, flavour and 2-3 signature features of one "
        "sentence each; the game sets hit dice, saves and armor from each class's role and key ability. "
        "Give every class a different deck gimmick from this list (id, the roles it suits, what it does), "
        "one that fits its flavour:\n" + _gimmicks()
    )


def _gimmicks() -> str:
    from app.play.cards import gimmicks as gm

    return gm.menu()


def regions_task(s: WorldSettings, n: int) -> str:
    return (
        f"Divide the continent into exactly {n} regions with varied biomes and a spread of danger from safe "
        "farmland to deadly wilds. At least one region should be fairly safe. Leave foes empty: the continent's "
        "beasts and monsters are made later."
    )


def factions_task(s: WorldSettings, n: int) -> str:
    return (
        f"Create exactly {n} factions with clashing goals. Each has a home region from the list above, "
        "a named leader, rivals among the other factions, and a reach: how much land it holds. Mix them: a few "
        "great powers, several regional ones, and some local or landless ones (guilds, cults, secret societies). "
        "Spread their homes over different regions. Give every leader a name that sounds unlike the others "
        "(no two starting with the same letters)."
    )


def settlements_task(s: WorldSettings, n: int) -> str:
    return (
        f"Create exactly {n} settlements spread over the regions above (every region should have at least one "
        "unless it is uninhabitable). Include at least one city or large town. Use region, faction and race "
        "names exactly as listed."
    )


def points_task(s: WorldSettings, n: int) -> str:
    return (
        f"Create exactly {n} points of interest for adventure: ruins, dungeons, lairs, shrines and the like, "
        "spread over the regions. Dangerous regions should hold the most dangerous places."
    )


def npcs_task(
    settlements: list[dict[str, Any]],
    per: int | list[int],
    races: list[str],
    factions: list[str],
    names: dict[str, list[str]] | None = None,
) -> str:
    """``per``: how many for each settlement (one number for all, or one each). A settlement
    with a ``ruler`` (a city's faction) has its ruler or governor among them."""
    counts = per if isinstance(per, list) else [per] * len(settlements)

    def line(t: dict[str, Any], n: int) -> str:
        ruler = f" One of them rules or governs it for {t['ruler']}." if t.get("ruler") else ""
        return f"- {t['name']} ({t['kind']}), {n} people: {t['description'][:160]}{ruler}"

    places = "\n".join(line(t, n) for t, n in zip(settlements, counts))
    pick = ""
    if names and any(names.values()):
        pool = "; ".join(f"{race}: {', '.join(ns)}" for race, ns in names.items() if ns)
        pick = f"Name each one from this list, matching their race (each name once): {pool}.\n"
    return (
        f"Create memorable non-player characters for these settlements, as many as each says:\n{places}\n\n"
        f"Race must be one of: {', '.join(races)}.\n"
        f"Faction must be one of: {', '.join(factions)}, or empty.\n"
        + pick
        + "Mix occupations (innkeepers, guards, scholars, merchants, rogues...). Give each a want and a secret."
    )


def opening_task(settlement_names: list[str]) -> str:
    return (
        "Write the opening of the campaign. Choose the starting settlement from this list: "
        f"{', '.join(settlement_names)} (prefer a safe-ish town). Write a second-person narration that sets the "
        "scene for a newly arrived adventurer, 2-4 adventure hooks rooted in the factions and places above (each with a short action "
        "the player could take to start it), "
        "and 1-4 legends that common folk tell."
    )


def materials_task() -> str:
    return (
        "Name this world's materials for its crafts and trades, six tiers each from the commonest to the rarest "
        "and most prized: metals, woods, fish, herbs and game animals. Fit them to the world's lands, peoples and "
        "magic; plain names are fine for the common tiers."
    )


def skills_task() -> str:
    return (
        "Give this world its own names for the twelve trades and skills people level by practice. For each standard "
        "skill (mining, woodcutting, fishing, herbalism, hunting, smithing, cooking, crafting, alchemy, woodworking, "
        "agility, thieving) name the version that fits this world and say in one sentence what it is. Keep what "
        "each one does: gathering stays gathering, making stays making."
    )


def grind_task(spots: list[dict]) -> str:
    lines = "\n".join(
        f"{i + 1}. In {s['region']} ({s['terrain']}, danger {s['danger']}/5): "
        + ", ".join(f["name"] for f in s["foes"])
        + (f"; led at times by {s['boss']['name']}" if s.get("boss") else "")
        for i, s in enumerate(spots)
    )
    return (
        "These are places where the same kind of foe keeps gathering, so fighters come to test themselves again "
        "and again. Each has a well or spring travellers drink from between fights. Give each a short evocative "
        "name and one sentence on what the place is and why these foes keep coming. Keep the order.\n" + lines
    )


def bosses_task(bosses: list[dict]) -> str:
    lines = "\n".join(
        f"{i + 1}. "
        + ("WORLD BOSS, " if b["world"] else "")
        + f"lair in {b['region']} ({b['terrain']}, danger {b['danger']}/5, level {b['level']})"
        + (f"; the greatest of the region's {b['kin']}s, or something that rules them" if b.get("kin") else "")
        for i, b in enumerate(bosses)
    )
    return (
        "Each region has one great foe in its lair, a boss heroes seek out for glory and treasure. The world "
        "bosses are the mightiest of all: legends that threaten the whole world, fit for a party at the height "
        "of its power. Give each a name, a title, one or two sentences on what it is and its lair, and its "
        "signature attack. Its lair and look must fit the land it lives in (no dunes in badlands, no reefs inland). "
        "Make them memorable and different from each other. Keep the order.\n" + lines
    )


def relics_task(quest: list[dict], curios: list[dict], uber: list[dict]) -> str:
    q = "\n".join(
        f"{i + 1}. Rests in {r['place']} ({r['region']}); its legend is told in {r['town'] or 'the region'}. Power: {r['power']}."
        for i, r in enumerate(quest)
    )
    c = "\n".join(f"{i + 1}. {x['text']}" for i, x in enumerate(curios))
    u = "\n".join(f"{i + 1}. {x['text']}" for i, x in enumerate(uber))
    return (
        "Write the relics of this world. QUEST RELICS are legendary treasures, each lying guarded in a ruin or "
        "dungeon; give each a name, a description, the legend told about it, its guardian and the guardian's "
        "attack. CURIOS are small lucky trinkets collectors prize; give each a name and a short description. "
        "GREAT RELICS are the mightiest treasures of all, each made whole from a hundred shards found only in "
        "the deadliest places; name each and describe it in a sentence, fitting its power. Keep every list in "
        "order and fit the world's tone.\nQUEST RELICS:\n" + q + "\nCURIOS:\n" + c + "\nGREAT RELICS:\n" + u
    )


def statuses_task(n: int) -> str:
    return (
        f"Invent {n} statuses that belong to this world: its poisons, curses, fears, blessings and wounds. Each "
        "replaces one of the game's own (like): poisoned, burning, frightened, blinded, prone, restrained, stunned, "
        "or might (a blessing). Give every one of those at least one, and a few two. Build each from 1-3 parts of "
        "the kit so it plays differently from the plain version, not just renamed: a curse might make its victim "
        "weaker AND lose HP; a mind-fog might cost cards. Keep it fair: the game prices each part and scales its "
        "stacks, so a strong status is simply applied less. One or two may linger after the fight with a checks "
        "part (a lingering wound, -2 to checks until a long rest). Names and words fit the world's tone."
    )


def rulebook_task(lines: str) -> str:
    return (
        "This world runs on FREE REIN: you set the numbers its fights and cards come from, and balance them "
        "yourself. Fit them to the world: a grim world can have foes that hit harder and heal that costs more; a "
        "heroic one, cheap healing and big swingy cards. Fights must still be fun: ordinary fights won most of the "
        "time in 2-8 rounds while costing some HP, a lone boss dangerous but beatable. The game will simulate "
        "fights with your numbers and tell you what misses.\n\n"
        "Set EVERY number below (key: what it is; the game's standard value; allowed range). Costlier cards must "
        "carry more, and minion < standard < elite < boss in both HP and hit.\n" + lines
    )


def rulebook_revise(failures: list[str], notes: list[str]) -> str:
    out = "The game simulated fights with your numbers. These miss the targets:\n" + "\n".join(f"- {f}" for f in failures[:12])
    if notes:
        out += "\nThese were outside the rules and were reset:\n" + "\n".join(f"- {n}" for n in notes[:12])
    return out + "\nWrite the whole rulebook again with numbers that fix this, keeping your world's feel."


def second_opinion_task(idea: str, lines: str) -> str:
    return (
        "Another model wrote these numbers for a world's card fights, and the game's simulator passed them. Look "
        "them over as a game designer: anything likely to feel bad in play (a dead card type, grindy fights, "
        "healing that makes danger pointless)? Say fine, or adjust with only the numbers you would change.\n"
        f"Its idea: {idea}\n{lines}"
    )


def peoples_numbers_task(lines: str) -> str:
    return (
        "FREE REIN: set the numbers of this world's classes and peoples yourself, to fit who they are. A class of "
        "frail scholars can have a d4 hit die and a big spell reserve; armored zealots a d12 and a small one. Keep "
        "every class fun and fair: the game simulates each in fights and every class must win most ordinary "
        "fights without one class far ahead of the others. For each CLASS: hit_die (4/6/8/10/12), "
        "armor_training (none/light/medium/heavy), exactly 2 saving_throws, 1-2 primary_abilities, pool_scale "
        "(0.5-1.5: its Focus pool). For each PEOPLE: 1-3 ability_bonuses (each -2 to +3, "
        "total +1 to +4; a weakness can pay for a strength) and speed (20-40).\n" + lines
    )


def peoples_numbers_revise(misses: list[str]) -> str:
    return (
        "The game checked and simulated your numbers. These need fixing:\n"
        + "\n".join(f"- {m}" for m in misses[:16])
        + "\nWrite all the numbers again, fixing these and keeping the rest."
    )


def foe_numbers_task(lines: str) -> str:
    return (
        "FREE REIN: set how tough (hp) and how hard-hitting (hit) each of this world's foes is, as multiples of "
        "what its threat level normally has (1 = standard). Make them feel like themselves: a lumbering brute "
        "might have hp 1.4 and hit 0.8, a glass-jawed assassin hp 0.6 and hit 1.6. Each must be 0.5-2, and hp "
        "times hit must stay between 0.7 and 1.5 so the foe is still worth its threat level.\n"
        "You may also give each foe up to 2 traits that fit it, by id (code sets their numbers and makes a foe "
        "with traits a little less tough to match); leave traits empty to let the game choose:\n"
        + _trait_menu() + "\nFoes:\n" + lines
    )


def _trait_menu() -> str:
    from app.play.cards import traits

    return traits.menu()


def foe_numbers_revise(misses: list[str]) -> str:
    return "These foes break the rules:\n" + "\n".join(f"- {m}" for m in misses[:20]) + "\nWrite every foe's numbers again, fixing these."


def pool_task(kind: str, n: int, lands: list[str], dangers: list[int]) -> str:
    """A batch of the continent's plants, animals or foes, aimed at the lands listed (the
    lands that still need the most), so every kind of land gets its own."""
    where = ", ".join(lands)
    spread = f"danger {min(dangers)}-{max(dangers)}" if dangers else "every danger"
    if kind == "plants":
        what = (f"Create exactly {n} plants of this continent, mostly for these lands: {where}. Tiers run from 1 "
                "(a common weed) to 6 (a legendary bloom); most are tiers 1-3, the rare ones grow in dangerous lands. "
                "A few are hazards to gather. Each grows in 1-3 kinds of land.")
    elif kind == "animals":
        what = (f"Create exactly {n} animals of this continent, mostly for these lands: {where}. Tiers run from 1 "
                "(common game) to 6 (legendary); most are tiers 1-3, the rare ones live in dangerous lands. Mix docile, "
                "wary and hostile ones; hostile ones attack travellers (give them a threat and how they fight). "
                "Each lives in 1-3 kinds of land.")
    else:
        what = (f"Create exactly {n} foes that may attack travellers on this continent, mostly in these lands: {where} "
                f"({spread}). Beasts, monsters, outlaws, cultists, raiders: whatever fits the world. Give each its threat "
                "(minion, standard, elite or boss), how it attacks, whether it fights at range, the kinds of land it "
                "haunts and how dangerous those lands are (1 safe ... 5 deadly).")
    return what


