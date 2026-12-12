"""Free rein foes: the world model sets how tough and hard-hitting each foe is.

Each region's foes get their own HP and blow, as multiples of their threat's curve in the
world's rulebook (a glass-jawed brute: HP 0.7, blow 1.6). Code keeps each inside 0.5-2
and keeps the two together (HP x blow) between 0.7 and 1.5, so a foe is still worth what
its threat says when the game fits an encounter to the party. Foes outside go back to the
model once with the reason; any still outside fight with the standard numbers. The result
rides in the world's rulebook ("foes"), so every fight picks it up.
"""

from __future__ import annotations

import json
from typing import Any

from app.llm.structured import LLMService
from app.rules import rulebook as rb
from app.storage.world_store import WorldStore
from app.worldgen import prompts, schemas

REVISIONS = 1
BOUNDS = (0.5, 2.0)
DANGER = (0.7, 1.5)  # HP x blow


def check(raw: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        hp, hit = float(raw.get("hp")), float(raw.get("hit"))
    except (TypeError, ValueError):
        return None, "no numbers"
    lo, hi = BOUNDS
    if not (lo <= hp <= hi and lo <= hit <= hi):
        return None, f"HP x{hp:g} and blow x{hit:g} must each be {lo:g}-{hi:g}"
    if not DANGER[0] <= hp * hit <= DANGER[1]:
        return None, f"HP x{hp:g} times blow x{hit:g} is {hp * hit:.2f}; keep it {DANGER[0]:g}-{DANGER[1]:g}"
    from app.play.cards import traits as tr

    out: dict[str, Any] = {"hp": round(hp, 2), "hit": round(hit, 2)}
    own = [str(getattr(t, "value", t)).strip().lower() for t in raw.get("traits") or []]
    own = list(dict.fromkeys(t for t in own if t in tr.TRAITS))[:2]
    if own:  # traits not on the list are ignored; none means the game picks by the foe's words
        out["traits"] = own
    return out, None


def settle(draft: dict[str, Any], foes: list[dict[str, Any]]) -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    by = {f["name"].strip().lower(): f for f in draft.get("foes") or []}
    kept: dict[str, dict[str, float]] = {}
    misses: dict[str, str] = {}
    for f in foes:
        raw = by.get(f["name"].strip().lower())
        nums, why = check(raw) if raw else (None, "no numbers")
        if nums:
            kept[f["name"].strip().lower()] = nums
        else:
            misses[f["name"]] = why or ""
    return kept, misses


def region_foes(regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for r in regions:
        for f in r.get("foes") or []:
            seen.setdefault(f["name"].strip().lower(), f)
    return list(seen.values())


PER_CALL = 15  # foes per reply, so a long list never runs a small model out of room


async def _write_chunk(llm: LLMService, store: WorldStore, foes: list[dict[str, Any]], context: str, system: str) -> list[dict[str, Any]]:
    lines = "\n".join(f"- {f['name']} ({getattr(f.get('threat'), 'value', f.get('threat'))}): {f.get('description', '')[:120]}" for f in foes)
    task = prompts.with_guidance(prompts.foe_numbers_task(lines), store.get_meta("guide:fr_foes"))
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task}]  # fmt: skip
    draft = (await llm.generate_json("worldgen", schemas.FoeNumbersList, messages)).model_dump(mode="json")
    kept, misses = settle(draft, foes)
    rounds = 0
    while misses and rounds < REVISIONS:
        rounds += 1
        messages += [{"role": "assistant", "content": json.dumps(draft)},
                     {"role": "user", "content": prompts.foe_numbers_revise([f"{k}: {v}" for k, v in misses.items()])}]  # fmt: skip
        draft = (await llm.generate_json("worldgen", schemas.FoeNumbersList, messages)).model_dump(mode="json")
        kept, misses = settle(draft, foes)
    return draft.get("foes") or []


async def write_foes(llm: LLMService, store: WorldStore, regions: list[dict[str, Any]], context: str, system: str) -> dict[str, Any]:
    foes = region_foes(regions)
    cached = store.get_meta("gen:fr_foes")
    if cached is None:
        done: list[dict[str, Any]] = list(store.get_meta("part:fr_foes") or [])
        at = int(store.get_meta("part:fr_foes:at") or 0)
        while at < len(foes):
            done += await _write_chunk(llm, store, foes[at : at + PER_CALL], context, system)
            at += PER_CALL
            store.set_meta("part:fr_foes", done)
            store.set_meta("part:fr_foes:at", at)
        cached = {"foes": done}
        store.set_meta("gen:fr_foes", cached)
        store.set_meta("part:fr_foes", None)
        store.set_meta("part:fr_foes:at", None)
    kept, misses = settle(cached, foes)
    book = dict(store.get_world_meta("rulebook") or rb.standard())
    book["foes"] = kept
    book["foe_misses"] = misses
    store.set_world_meta("rulebook", book)
    rb.activate(book)
    return book


def report_lines(store: WorldStore) -> list[str]:
    book = store.get_world_meta("rulebook") or {}
    if "foes" not in book:
        return []
    from app.play.cards import traits as tr

    lines = ["\n### Foes", "| Foe | HP | Blow | Traits |", "|---|---|---|---|"]
    for name, n in sorted(book["foes"].items()):
        names = ", ".join(tr.TRAITS[t]["name"] for t in n.get("traits") or [] if t in tr.TRAITS) or "the game's pick"
        lines.append(f"| {name.title()} | x{n['hp']:g} | x{n['hit']:g} | {names} |")
    for name, why in (book.get("foe_misses") or {}).items():
        lines.append(f"| {name} (standard numbers: {why}) | x1 | x1 | the game's pick |")
    return lines
