"""The story: starting an adventure, talking to the DM, checks, reputation, the journal, quests.

Part of the play session (see ``app.play.session``, which re-exports every name)."""

from __future__ import annotations

import asyncio
from typing import Any
from app.llm.structured import LLMService
from app.play import clock as clk
from app.play import companion as comp
from app.play import quests as qst
from app.play import renown as ren
from app.play import reputation as rep_
from app.play import shop
from app.play import parties as pty
from app.play import relics as rel
from app.play import pets as pet_
from app.play import board as brd
from app.play import track as trk
from app.play.cards import fight as cfight
from app.play.cards.foes import DIFFICULTY as DIFFICULTIES
from app.play.cards import statuses as cst
from app.play.dm import DMTurn, check_label, check_modifier, dm_turn, maybe_summarize
from app.characters import powers as pw
from app.rules import items as itm
from app.rules import leveling as lvl
from app.rules.dice import Dice
from app.storage.world_store import ADVENTURE, WorldStore
from app.worldgen import people as ppl
from app.worldgen.pipeline import NameMatcher
from app.play.hubs import core as _core
from app.play.hubs import fights as _fights
from app.play.hubs import hero as _hero


# ---- starting ------------------------------------------------------------------


async def start(
    llm: LLMService,
    store: WorldStore,
    character_id: str,
    restart: bool = False,
    difficulty: str = "normal",
    permadeath: bool = False,
) -> dict[str, Any]:
    character = store.get_character(character_id)
    if not character:
        raise _core.PlayError("No such character")
    if character.get("dead"):
        raise _core.PlayError(f"{character['name']} is dead. Their story is over.")
    if pty.party_of(store, character_id):
        raise _core.PlayError("Leave your party before starting a new story")
    if _core.get_play(store) and not restart:
        raise _core.PlayError("An adventure is already under way in this world")
    if "powers" not in character:  # heroes made before spells and abilities existed
        character.update(_core._combat_sheet(store, character))
        await pw.setup_powers(llm, store, character)
        _core._save_character(store, character)
    store.clear_messages()
    store.set_meta("summary", None)
    store.save_quests([])
    start_meta = store.get_meta("start") or {}
    if start_meta.get("hex"):
        store.set_meta("party", {"hex": start_meta["hex"]})
    if store.get_meta("clock") is None:  # the world's clock: one hero starting doesn't reset it
        store.set_meta("clock", {"day": 1})
    opening = store.get_meta("opening") or {}
    hooks = [hook_action(h) for h in opening.get("hooks", [])][:3]
    store.add_message(
        "dm",
        opening.get("narration") or "Your adventure begins.",
        {"title": opening.get("title", ""), "hooks": opening.get("hooks", [])},
        0,
    )
    character["hp"] = character["max_hp"]
    if not character.get("inventory") and not character.get("kit_given"):
        character.update(_core._combat_sheet(store, character))  # heroes made before stage 6
        itm.starting_kit(character)
    character["kit_given"] = True
    character["location"] = {
        "settlement_id": start_meta.get("settlement_id"),
        "hex": start_meta.get("hex"),
    }
    _core._save_character(store, character)
    store.set_meta(
        "play",
        {
            "character_id": character_id,
            "turn": 0,
            "mode": "explore",
            "pending_check": None,
            "combat": None,
            "suggestions": hooks,
            "difficulty": difficulty if difficulty in DIFFICULTIES else "normal",
            "permadeath": bool(permadeath),
            "over": False,
        },
    )
    if start_meta.get("settlement_id"):
        store.set_lore_discovered(start_meta["settlement_id"])
    store.log_event("play_started", {"character_id": character_id})
    return _core.view(store)


def hook_action(hook: dict[str, Any]) -> str:
    """A suggestion chip for an opening hook, worded as something to do."""
    action = (hook.get("action") or "").strip()
    return action or f"Look into {hook['title']}"


# ---- applying a DM turn ------------------------------------------------------------


def _apply_turn(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    turn: DMTurn,
    dice: Dice,
    *,
    allow_check: bool,
    allow_combat: bool,
) -> cfight.CardFight | None:
    """Store the DM's narration and act on its requests. Returns a fight that just started."""
    data: dict[str, Any] = {}
    play["pending_check"] = None
    if allow_check and turn.needs_check:
        skill = turn.check.skill.value
        roller = _roller(store, character, getattr(turn.check, "roller", ""))
        play["pending_check"] = {
            "skill": skill,
            "label": check_label(skill),
            "dc": turn.check.dc,
            "reason": turn.check.reason,
            "mode": turn.check.mode.value,
            "modifier": check_modifier(roller, skill),
            "hero": roller["id"],
            "name": roller["name"],
        }
        from app.play import challenge as chl

        play["pending_check"]["stake"] = chl.stake(check_label(skill), roller)  # what failing costs
        play["pending_check"]["target"] = chl.target(turn.check.dc)
        data["check"] = play["pending_check"]
    store.add_message("dm", turn.narration, data, play["turn"])
    _meet(store, play, character, turn.new_people)
    found = _core.discover(store, [], turn.narration, play["turn"])
    trk.add(store, character, "lore", len(found or []), play["turn"])
    xp = trk.scene(play, character)
    if xp:
        store.add_message("quest", f"Story streak: {play['story_streak']} scenes in a row. +{xp} XP.", {"streak": play["story_streak"], "xp": xp}, play["turn"])
    play["suggestions"] = suggest(store, character, turn.suggestions)
    _fights._take_items(store, play, character, turn.items_found, "found")
    _react(store, play, getattr(turn, "companions", None))
    _reputation(store, play, turn.reputation, character)
    _quest_progress(store, play, character, turn.quest_updates)
    if turn.quest_offer:
        qst.offer(store, turn.quest_offer, int(character.get("level", 1)), play["turn"])
    if (
        allow_combat
        and turn.start_combat
        and turn.enemies
        and not play["pending_check"]
    ):
        specs = foe_specs(store, [e.model_dump(mode="json") for e in turn.enemies])
        fight = _fights._new_fight(store, play, character, specs, dice)
        _fights._open_fight(store, play, character, fight)
        return fight
    return None


def foe_specs(store: WorldStore, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill in what the DM left out about its foes: a foe the world already knows (one of
    a region's) brings its own attack, range and look; others get plain defaults."""
    known = [f for r in store.list_entities("region") for f in r["data"].get("foes") or [] if f.get("name")]
    matcher = NameMatcher({f["name"]: str(i) for i, f in enumerate(known)})
    out = []
    for spec in specs:
        hit = matcher.match(spec.get("name"))
        foe = known[int(hit)] if hit is not None else {}
        out.append(
            {
                **spec,
                "attack_name": spec.get("attack_name") or foe.get("attack_name") or "an attack",
                "ranged": bool(spec.get("ranged") or foe.get("ranged")),
                "description": spec.get("description") or foe.get("description") or "",
            }
        )
    return out


def suggest(store: WorldStore, character: dict[str, Any], from_dm: list[str]) -> list[str]:
    """The action chips: the DM's two, plus one from the game's own records, so the player
    always has a lead to follow (an active quest's place, or someone to talk to here)."""
    chips = [s.strip() for s in from_dm if s and s.strip()][:2]
    extra = ""
    here = (character.get("location") or {}).get("settlement_id")
    for q in qst.active(store):
        marker = q.get("marker") or {}
        place = marker.get("place")
        if place and marker.get("hex") != (character.get("location") or {}).get("hex"):
            extra = f"Head for {place} ({q['title']})"
            break
    if not extra and here:
        people = [
            n["name"]
            for n in store.list_entities("npc")
            if n["data"].get("settlement_id") == here and n["data"].get("status") != "dead"
        ]
        if people:
            turn = int((_core.get_play(store) or {}).get("turn", 0))
            extra = f"Talk to {people[turn % len(people)]}"
    if extra and not any(extra.split(" (")[0].lower() in c.lower() for c in chips):
        chips.append(extra)
    return chips[:3]


def _roller(store: WorldStore, character: dict[str, Any], name: str) -> dict[str, Any]:
    """Which hero the DM asked to roll (the acting hero if it named no one we know)."""
    fellows = _core._fellows(store, character)
    if not fellows or not (name or "").strip():
        return character
    heroes = [character, *fellows]
    hero_id = NameMatcher({h["name"]: h["id"] for h in heroes}).match(name)
    return next((h for h in heroes if h["id"] == hero_id), character)


def _meet(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], people: list[Any]
) -> None:
    """People the DM named for the first time join the codex."""
    if people:
        where = (character.get("location") or {}).get("settlement_id")
        met = qst.meet_people(store, people, where, play["turn"])
        trk.add(store, character, "people", len(met or []), play["turn"])


def _quest_progress(
    store: WorldStore, play: dict[str, Any], character: dict[str, Any], updates: list[Any]
) -> None:
    """Tick off quest steps; a finished quest pays out to the hero and companions."""
    if not updates:
        return
    party = _core._party(store, play)
    _quests_closed(store, play, character, party, qst.apply_updates(store, updates, character, party, play["turn"]))


def _track_quests(store: WorldStore, play: dict[str, Any], character: dict[str, Any], event: str, **kw: Any) -> None:
    """Let the game tick typed quest steps (arrived, won a fight there, spoke to someone)."""
    if not qst.active(store):
        return
    party = _core._party(store, play)
    _quests_closed(store, play, character, party, qst.track(store, event, character, party, play["turn"], **kw))


def _quests_closed(
    store: WorldStore,
    play: dict[str, Any],
    character: dict[str, Any],
    party: list[dict[str, Any]],
    closed: list[dict[str, Any]],
) -> None:
    done = [q for q in closed if q["status"] == "completed"]
    if not done:
        return
    for fellow in _core._fellows(store, character):  # the whole party is paid
        for q in done:
            fellow["xp"] = int(fellow.get("xp", 0)) + int(q["reward"]["xp"])
            fellow["gold"] = int(fellow.get("gold", 0)) + int(q["reward"]["gold"])
        _core._save_character(store, fellow)
    for ally in party:
        _hero._companion_levels(store, play, ally)
        _core._save_character(store, ally)
    ready = lvl.status(character)
    if ready["pending"]:
        store.add_message(
            "quest",
            f"You have enough experience to reach level {ready['level'] + 1}: level up when you're ready.",
            {"event": "level"},
            play["turn"],
        )


def _reputation(
    store: WorldStore, play: dict[str, Any], changes: list[Any], character: dict[str, Any] | None = None
) -> None:
    """Record how the scene changed people's view of the player, and note it in the log. Each
    warmer view is a good deed: a little renown in the region (``play.renown``)."""
    if not changes:
        return
    good = 0
    day = int((store.get_meta("clock") or {}).get("day", 1))
    for moved in rep_.apply_changes(store, changes, day):
        if not moved["change"]:
            continue
        store.set_lore_discovered(moved["id"])
        warmer = moved["change"] > 0
        verb = "thinks better of you" if warmer else "thinks less of you"
        if moved["kind"] != "npc":
            verb = "warms to you" if warmer else "turns against you"
        text = f"{moved['name']} {verb} ({moved['change']:+d}): {moved['reason']}."
        store.add_message("reputation", text, moved, play["turn"])
        store.log_event("reputation", moved)
        good += warmer
    if good and character is not None and ren.award(store, character, ren.GOOD_WORD * good, "good word spreads", play["turn"]):
        _core._save_character(store, character)


def _react(store: WorldStore, play: dict[str, Any], reactions: Any) -> None:
    """Companions speak and their approval moves; they may warn the player, leave, or fall out
    with each other."""
    party = _core._party(store, play)
    if not reactions or not party:
        return
    matcher = NameMatcher({c["name"]: c["id"] for c in party})
    paired: dict[str, Any] = {}
    for r in reactions:
        cid = matcher.match(r.who)
        if cid and cid not in paired:
            paired[cid] = r
    for r in reactions:  # a reaction under the wrong name goes to whoever hasn't spoken
        if r not in paired.values():
            free = next((c["id"] for c in party if c["id"] not in paired), None)
            if free:
                paired[free] = r
    gone: set[str] = set()
    for c in party:
        reaction = paired.get(c["id"])
        if reaction is None:
            continue
        if reaction.says.strip():
            store.add_message(
                "companion",
                reaction.says.strip(),
                {"name": c["name"], "id": c["id"]},
                play["turn"],
            )
        change = comp.apply_reaction(c, reaction)
        if change["delta"]:
            store.log_event(
                "approval",
                {"companion": c["id"], "delta": change["delta"], "approval": c["companion"]["approval"]},
            )
        if change["leave"]:
            gone.add(c["id"])
            store.add_message(
                "companion_left",
                f"{c['name']} has had enough and leaves the party.",
                {"id": c["id"]},
                play["turn"],
            )
        elif change["warn"]:
            store.add_message(
                "companion_warn",
                f"{c['name']} is unhappy with how things are going. Keep crossing them and they'll leave.",
                {"id": c["id"]},
                play["turn"],
            )
        other = next((o for o in party if o["id"] != c["id"]), None)
        if other and reaction.toward_other and other["id"] not in gone and c["id"] not in gone:
            fell = comp.apply_bond(c, other, reaction.toward_other)
            if fell["split"]:
                # The one who likes the player less is the one who goes.
                leaver = min((c, other), key=lambda x: x["companion"]["approval"])
                leaver["companion"]["status"] = "left"
                gone.add(leaver["id"])
                store.add_message(
                    "companion_left",
                    f"{leaver['name']} won't travel another day beside "
                    f"{(other if leaver is c else c)['name']}, and leaves the party.",
                    {"id": leaver["id"]},
                    play["turn"],
                )
            elif fell["clash"]:
                store.add_message(
                    "companion_warn",
                    f"{c['name']} and {other['name']} are at each other's throats. {c['name']} wants you to choose: "
                    f"part ways with {other['name']}, or expect one of them to walk.",
                    {"id": c["id"], "other": other["id"]},
                    play["turn"],
                )
    for c in party:
        if c["id"] in gone:
            c["companion"]["status"] = "left"
            qst.drop_personal(store, c["id"], play["turn"])
        _core._save_character(store, c)
    if gone:
        play["companions"] = [x for x in play.get("companions", []) if x not in gone]


# Journal notes being written right now, one per adventure, so a quick second turn doesn't
# start another over the same events.
_journaling: dict[tuple[str, str], asyncio.Task] = {}


def journal_later(llm: LLMService, store: WorldStore) -> asyncio.Task | None:
    """Bring the campaign journal up to date after the turn is answered, not before.

    The player reads and types while it's written; their next turn just starts from the
    notes as they stand. A failure is logged and tried again after a later turn.
    """
    key = (str(store.path), ADVENTURE.get())
    running = _journaling.get(key)
    if running and not running.done():
        return None

    async def run() -> None:
        try:
            await maybe_summarize(llm, store)
        except Exception:  # noqa: BLE001 - a failed note must never touch the game
            _core.log.warning("Couldn't update the story summary", exc_info=True)
        finally:
            _journaling.pop(key, None)

    try:
        task = asyncio.get_running_loop().create_task(run())  # copies the adventure context
    except RuntimeError:  # no event loop (a plain function call in a script)
        return None
    _journaling[key] = task
    return task


async def journal_settled() -> None:
    """Wait for journal notes still being written (for tests and scripts)."""
    while _journaling:
        await asyncio.gather(*list(_journaling.values()), return_exceptions=True)


# ---- player actions --------------------------------------------------------------


async def _ensure_powers(
    llm: LLMService, store: WorldStore, play: dict[str, Any], character: dict[str, Any]
) -> None:
    """Heroes and companions from games begun before spells existed get theirs now."""
    if "powers" not in character:
        character.update(_core._combat_sheet(store, character))
        await pw.setup_powers(llm, store, character)
        _core._save_character(store, character)
    for ally in _core._party(store, play):
        if "powers" not in ally:
            await pw.setup_powers(llm, store, ally)
            _core._save_character(store, ally)


async def act(
    llm: LLMService,
    dice: Dice,
    store: WorldStore,
    text: str,
    power_note: str = "",
    group: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One DM turn. With ``group`` (several players' actions gathered in one window, each
    {hero, name, text}), the DM answers them all in one scene."""
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError(_core.fight_busy(play))
    if play.get("challenge"):
        raise _core.PlayError("Finish the challenge first: play your cards or pass the round")
    await _ensure_powers(llm, store, play, character)
    await ppl.ensure(llm, store, (character.get("location") or {}).get("settlement_id"))
    text = text.strip()
    if group and len(group) > 1:
        said = "\n".join(f'- {g["name"]}: "{g["text"].strip()}"' for g in group)
        task = (
            f"The players act together this turn:\n{said}\n"
            + power_note
            + "Respond as the DM to all of them in one scene. If an outcome is uncertain, fill check for the "
            "most important attempt (name who makes it in check.roller) and stop before its result."
        )
    else:
        group = [{"hero": character["id"], "name": character["name"], "text": text}]
        task = (
            f'The player says: "{text}"\n'
            + power_note
            + "Respond as the DM. If the outcome is uncertain, fill check and stop before the result."
        )
    if play.get("pending_check"):
        task += f" (They chose not to attempt: {play['pending_check']['reason']}.)"
    turn = await dm_turn(
        llm, store, character, _core._party_hex(store), task, _core._party(store, play)
    )
    play["turn"] += 1
    for g in group:
        store.add_message("player", g["text"].strip(), {"hero": g["hero"], "name": g["name"]}, play["turn"])
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=True, allow_combat=True
    )
    if not fight:  # naming someone in their town counts as speaking with them
        here = (character.get("location") or {}).get("settlement_id")
        _track_quests(store, play, character, "speak", text=" ".join(g["text"] for g in group), here=here)
    if not fight and not play.get("pending_check"):
        fight = _fights._guards(store, play, character, dice)
    if fight and fight.status != "active":
        await _fights._end_combat(llm, store, play, character, fight, dice)
    return await _fights._finish(llm, store, play, character)


def _check_bonus(roller: dict[str, Any], skill: str) -> int:
    return (
        check_modifier(roller, skill) + cst.check_bonus(roller) + rel.bonus(roller, "check")
        + pet_.check_bonus(roller, skill)
    )


async def roll_check(llm: LLMService, dice: Dice, store: WorldStore) -> dict[str, Any]:
    """Take on the DM's check: a skill challenge played with the roller's own deck
    (``play.challenge``). Starting it calls no model; the DM narrates when it ends."""
    play, character = _core._require(store)
    check = play.get("pending_check")
    if play.get("challenge"):
        return _core.view(store)
    if not check:
        raise _core.PlayError("There's no check to take on")
    from app.play import challenge as chl
    from app.play.cards import decks as cdecks

    roller = character if check.get("hero") in (None, "", character["id"]) else (store.get_character(check["hero"]) or character)
    deck = cdecks.build_deck(roller)
    seed = dice.rng.randrange(1 << 30)
    play["challenge"] = chl.start(check, roller, deck, _check_bonus(roller, check["skill"]), seed)
    store.set_meta("play", play)
    return _core.view(store)


async def play_challenge(llm: LLMService, dice: Dice, store: WorldStore, uids: list[str]) -> dict[str, Any]:
    """Play a round of the skill challenge; when it ends, pay out or charge the stake, and
    the DM narrates the outcome."""
    from app.play import challenge as chl

    play, character = _core._require(store)
    ch = play.get("challenge")
    if not ch:
        raise _core.PlayError("There's no challenge under way")
    try:
        chl.play_round(ch, uids)
    except chl.ChallengeError as e:
        raise _core.PlayError(str(e)) from e
    if not ch["done"]:
        store.set_meta("play", play)
        return _core.view(store)
    play["challenge"] = None
    check = play.get("pending_check") or {}
    roller = character if ch["hero"] == character["id"] else (store.get_character(ch["hero"]) or character)
    success = bool(ch["success"])
    mode = f" with {ch['mode']}" if ch["mode"] != "normal" else ""
    whose = f"{roller['name']}'s " if roller["id"] != character["id"] or _core._fellows(store, character) else ""
    if success:
        gain = chl.xp(ch)
        roller["xp"] = int(roller.get("xp", 0)) + rel.boosted(roller, "xp", gain)
        paid = f" +{gain} XP"
        sx = chl.skill_xp(ch)
        if sx:
            roller.setdefault("skill_xp", {})[sx[0]] = float(roller.get("skill_xp", {}).get(sx[0], 0)) + sx[1]
            paid += f", +{sx[1]} {sx[0].capitalize()} XP"
    else:
        cost = ch["stake"]
        if cost["kind"] == "hp":
            roller["hp"] = max(1, int(roller["hp"]) - int(cost["amount"]))
        elif cost["kind"] == "gold":
            roller["gold"] = max(0, int(roller.get("gold", 0)) - int(cost["amount"]))
        else:
            play["short_rests"] = int(play.get("short_rests", 0)) + 1
        paid = f" It costs {cost['text']}."
    from app.play.hubs import delve as _delve

    _delve.after_check(store, play, character, success)
    _core._save_character(store, roller)
    verdict = "Success" if success else "Failure"
    text = (f"{whose}{ch['label']} challenge{mode} (DC {ch['dc']}) to {ch['reason']}: {ch['score']} of {ch['target']} "
            f"in {ch['round']} round{'s' if ch['round'] > 1 else ''}. {verdict}.{paid}")  # fmt: skip
    play["turn"] += 1
    store.add_message("roll", text, {"challenge": chl.view(ch), "check": check, "success": success}, play["turn"])
    store.log_event("check", {"check": check, "score": ch["score"], "target": ch["target"], "success": success})
    task = (
        f"{roller['name'] if whose else 'The player'} attempted to {ch['reason']} ({ch['label']}, DC {ch['dc']}). "
        f"The attempt is a {'SUCCESS' if success else 'FAILURE'}"
        f"{'' if success else ' and costs ' + ch['stake']['text']}. Narrate exactly that outcome. "
        "Do not ask for another check now."
    )
    turn = await dm_turn(
        llm, store, character, _core._party_hex(store), task, _core._party(store, play)
    )
    fight = _apply_turn(
        store, play, character, turn, dice, allow_check=False, allow_combat=True
    )
    if fight and fight.status != "active":
        await _fights._end_combat(llm, store, play, character, fight, dice)
    return await _fights._finish(llm, store, play, character)


def quest_marker(store: WorldStore, quest_id: str, place_id: str | None) -> dict[str, Any]:
    """Pin a quest to a place on the map, or clear its marker. No model call."""
    _core._require(store)
    try:
        qst.set_marker(store, quest_id, place_id)
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    return _core.view(store)


def notice_board(store: WorldStore) -> dict[str, Any]:
    """The notice board of the settlement the party stands in. No model call."""
    _, character = _core._require(store)
    town = shop.settlement_here(store)
    if not town:
        return {"town": None, "jobs": []}
    day = clk.read(store)["day"]
    return {"town": town["name"], "jobs": brd.board(store, town, day, int(character.get("level", 1)))}


def take_job(store: WorldStore, job_id: str) -> dict[str, Any]:
    play, character = _core._require(store)
    if play["mode"] == "combat":
        raise _core.PlayError("Not in the middle of a fight")
    town = shop.settlement_here(store)
    if not town:
        raise _core.PlayError("There's no notice board out here")
    try:
        brd.take(store, town, clk.read(store)["day"], job_id, character, play["turn"])
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    _core._save_character(store, character)
    store.set_meta("play", play)
    return _core.view(store)


def quest_action(store: WorldStore, quest_id: str, action: str) -> dict[str, Any]:
    """Accept, decline or abandon a quest. No model call: the DM hears of it next turn."""
    play, _ = _core._require(store)
    fn = {"accept": qst.accept, "decline": qst.decline, "abandon": qst.abandon}.get(action)
    if fn is None:
        raise _core.PlayError("Accept, decline or abandon")
    try:
        fn(store, quest_id, play["turn"])
    except ValueError as e:
        raise _core.PlayError(str(e)) from e
    return _core.view(store)
