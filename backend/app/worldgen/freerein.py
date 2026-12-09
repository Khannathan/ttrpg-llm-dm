"""Free rein: the world model writes the world's rulebook, and balances it itself.

The step (``write_rulebook``) asks for every number in app/rules/rulebook.SPEC, then:

1. ``rulebook.check`` keeps each inside its (wide) bounds and in order; anything outside
   falls back to the code's own value, with a note;
2. ``sim.judge`` plays fights with the result (every role, ranks 1/5/10, a lone boss)
   against the code's fun targets;
3. what misses goes back to the model, which writes the rulebook again: up to three
   rounds of revision.

Still failing after that, the world uses the code's standard numbers, and says so: the
rulebook's ``source`` is "standard" and the codex's Balance report tells the player why.
With "second opinion" on, the DM model then reviews a passing rulebook, and its changes
are kept only if they pass the same checks.

The accepted draft is cached as ``gen:rulebook`` (a resumed or reviewed world settles it
again without asking the model); the result lives in world meta "rulebook".
"""

from __future__ import annotations

from typing import Any

from app.llm.structured import LLMService
from app.rules import rulebook as rb
from app.rules import sim
from app.storage.world_store import WorldStore
from app.worldgen import prompts, schemas
from app.worldgen.settings import WorldSettings

REVISIONS = 3
META = "rulebook"
LABELS = {
    "cards.budget.0": "what a 0-Action card carries at level 1",
    "cards.budget.1": "what a 1-Action card carries",
    "cards.budget.2": "what a 2-Action card carries",
    "cards.budget.3": "what a 3-Action card carries",
    "cards.level_growth": "how much stronger cards and foes get per rank of 5 levels (0.2 = +20%)",
    "cards.area_factor": "how much more damage to a whole row is worth than to one foe",
    "cards.allies_factor": "how much more help to every ally is worth than to one",
    "price.damage": "1 damage (the unit; keep 1)",
    "price.guard": "1 Guard (blocks this round)",
    "price.ward": "1 Ward (blocks all fight)",
    "price.heal": "1 HP healed",
    "price.might": "1 Might (+1 damage per attack, all fight)",
    "price.draw": "drawing 1 card",
    "price.action": "gaining 1 Action",
    "price.cleanse": "removing harmful statuses",
    "foes.minion.hp": "a minion's HP at level 1",
    "foes.minion.hit": "a minion's blow",
    "foes.standard.hp": "a standard foe's HP",
    "foes.standard.hit": "a standard foe's blow",
    "foes.elite.hp": "an elite's HP",
    "foes.elite.hit": "an elite's blow",
    "foes.boss.hp": "a boss's HP",
    "foes.boss.hit": "a boss's blow",
    "rarity.step": "how much stronger gear gets per rarity step (0.1 = +10%)",
    "loot.common": "how often dropped gear is common (a weight)",
    "loot.uncommon": "how often it is uncommon",
    "loot.rare": "how often it is rare",
    "loot.epic": "how often it is epic",
    "loot.legendary": "how often it is legendary",
    "economy.prices": "every price in shops, against the standard (1 = standard)",
    "economy.gold": "the gold foes carry, against the standard (keep prices / gold 0.6-1.6)",
}


def spec_lines(numbers: dict[str, float] | None = None) -> str:
    out = []
    for key, (default, lo, hi) in rb.SPEC.items():
        now = f"; yours: {numbers[key]:g}" if numbers and key in numbers else ""
        out.append(f"- {key}: {LABELS.get(key, key)}; standard {default:g}; range {lo:g}-{hi:g}{now}")
    return "\n".join(out)


def _numbers(draft: dict[str, Any]) -> dict[str, Any]:
    return {n["key"]: n["value"] for n in draft.get("numbers") or []}


def settle(draft: dict[str, Any]) -> dict[str, Any]:
    """Check a draft and simulate it: the rulebook as it would be used, and its report."""
    numbers, notes, fell = rb.check(_numbers(draft))
    book = {"numbers": numbers}
    verdict = sim.judge(book)
    if len(fell) > len(rb.SPEC) // 4:
        verdict["ok"] = False
        verdict["failures"] = [f"{len(fell)} of {len(rb.SPEC)} numbers were missing or out of range"] + verdict["failures"]
    return {
        "numbers": numbers,
        "idea": draft.get("idea", ""),
        "notes": notes,
        "fell": fell,
        "ok": verdict["ok"],
        "failures": verdict["failures"],
        "results": verdict["results"],
    }


async def write_rulebook(
    llm: LLMService, store: WorldStore, settings: WorldSettings, context: str, system: str
) -> dict[str, Any]:
    """The free rein step: draft, check, simulate, revise; keep the result in world meta."""
    cached = store.get_meta("gen:rulebook")
    if cached is not None:
        result = settle(cached)
        rounds = int((store.get_world_meta(META) or {}).get("rounds", 0))
        return keep(store, result, rounds, (store.get_world_meta(META) or {}).get("opinion"))

    task = prompts.with_guidance(prompts.rulebook_task(spec_lines()), store.get_meta("guide:rulebook"))
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task},
    ]
    draft = (await llm.generate_json("worldgen", schemas.Rulebook, messages)).model_dump(mode="json")
    result = settle(draft)
    rounds = 0
    while not result["ok"] and rounds < REVISIONS:
        rounds += 1
        messages += [
            {"role": "assistant", "content": _as_text(draft)},
            {"role": "user", "content": prompts.rulebook_revise(result["failures"], result["notes"])},
        ]
        draft = (await llm.generate_json("worldgen", schemas.Rulebook, messages)).model_dump(mode="json")
        result = settle(draft)

    opinion = None
    if result["ok"] and settings.second_opinion:
        opinion, draft, result = await _second_opinion(llm, draft, result, system)
    store.set_meta("gen:rulebook", draft)
    return keep(store, result, rounds, opinion)


async def _second_opinion(
    llm: LLMService, draft: dict[str, Any], result: dict[str, Any], system: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    task = prompts.second_opinion_task(draft.get("idea", ""), spec_lines(result["numbers"]))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    said = (await llm.generate_json("dm", schemas.SecondOpinion, messages)).model_dump(mode="json")
    opinion = {"verdict": said["verdict"], "notes": said["notes"], "kept": False}
    if said["verdict"] == "adjust" and said["numbers"]:
        changed = {**_numbers(draft), **_numbers(said)}
        new_draft = {**draft, "numbers": [{"key": k, "value": v} for k, v in changed.items()]}
        new = settle(new_draft)
        if new["ok"]:
            opinion["kept"] = True
            return opinion, new_draft, new
    return opinion, draft, result


def _as_text(draft: dict[str, Any]) -> str:
    import json

    return json.dumps(draft)


def keep(store: WorldStore, result: dict[str, Any], rounds: int, opinion: dict[str, Any] | None) -> dict[str, Any]:
    """Save the world's rulebook: the model's numbers if they passed, else the code's."""
    if result["ok"]:
        source = "mixed" if result["fell"] else "ai"
        numbers = result["numbers"]
    else:
        source = "standard"
        numbers = dict(rb.DEFAULTS)
    book = {
        "numbers": numbers,
        "source": source,
        "idea": result.get("idea", ""),
        "fell": result["fell"] if result["ok"] else sorted(rb.SPEC),
        "notes": result["notes"],
        "failures": result["failures"],
        "rounds": rounds,
        "results": result["results"],
        "opinion": opinion,
    }
    store.set_world_meta(META, book)
    rb.activate(book)
    return book


def of(store: WorldStore) -> dict[str, Any] | None:
    return store.get_world_meta(META)


def is_standard(store: WorldStore, key: str) -> bool:
    """Whether this number fell back to the code's (for a "standard numbers" mark)."""
    book = of(store)
    return bool(book) and key in (book.get("fell") or [])


def report(store: WorldStore) -> None:
    """The codex's Balance report: what the world's numbers are and how they were judged."""
    book = of(store)
    if not book:
        return
    head = {
        "ai": "This world runs on numbers its own AI wrote, and the game's simulated fights passed them.",
        "mixed": "This world runs on numbers its own AI wrote; a few fell outside the rules and use the standard ones.",
        "standard": "The AI's numbers for this world kept missing the game's targets, so it uses the standard numbers.",
    }[book["source"]]
    lines = [head]
    if book.get("idea"):
        lines.append(f"\n*The idea:* {book['idea']}")
    if book.get("rounds"):
        lines.append(f"\nIt took {book['rounds']} round{'s' if book['rounds'] > 1 else ''} of revision.")
    lines.append("\n| Number | This world | Standard |\n|---|---|---|")
    for key, (default, _, _) in rb.SPEC.items():
        mark = " (standard numbers)" if key in (book.get("fell") or []) and book["source"] != "standard" else ""
        lines.append(f"| {LABELS.get(key, key)} | {book['numbers'][key]:g}{mark} | {default:g} |")
    if book.get("notes"):
        lines.append("\n*Reset by the rules:* " + "; ".join(book["notes"]))
    if book["source"] == "standard" and book.get("failures"):
        lines.append("\n*What still missed:* " + "; ".join(book["failures"][:6]))
    op = book.get("opinion")
    if op:
        took = "its changes were kept" if op.get("kept") else "nothing was changed"
        lines.append(f"\n*Second opinion ({op['verdict']}, {took}):* {op.get('notes', '')}")
    from app.worldgen import fr_peoples

    from app.worldgen import fr_foes

    lines += fr_peoples.report_lines(store)
    lines += fr_foes.report_lines(store)
    store.add_lore("Balance report", "world", "\n".join(lines), tags=["free-rein"])
