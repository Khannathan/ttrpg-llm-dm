"""Free rein peoples and classes: the world model writes their numbers.

Classes: hit die, armor training, saves, primary abilities and the size of their pool or
slots. Peoples: ability bonuses and speed. Code keeps each inside the rules (``check``),
then plays every class through simulated fights at ranks 1, 5 and 10, with the world's
rulebook, against the code's fun targets and against each other (no class may win far
more often than the weakest). Classes that miss go back to the model, up to three rounds;
any still missing, and anything outside the rules, use the tested template ("standard
numbers"), and the codex says so.

The result is world meta "peoples_numbers"; the pipeline's ``assemble`` writes it into
each class and people, where the templates keep a world's own numbers.
"""

from __future__ import annotations

from typing import Any

from app.llm.structured import LLMService
from app.rules import sim
from app.rules.templates import ABILITIES, ROLES, apply_class_template
from app.storage.world_store import WorldStore
from app.worldgen import prompts, schemas

REVISIONS = 3
META = "peoples_numbers"
DIES = (4, 6, 8, 10, 12)
ARMOR = ("none", "light", "medium", "heavy")
SPREAD = 0.2  # the best class may win at most this much more often than the weakest
RANKS = (1, 5, 10)


def check_class(raw: dict[str, Any], klass: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    name = klass["name"]
    notes: list[str] = []
    try:
        die = int(raw.get("hit_die"))
    except (TypeError, ValueError):
        return None, [f"{name}: no hit die"]
    if die not in DIES:
        fixed = min(DIES, key=lambda d: abs(d - die))
        notes.append(f"{name}: hit die d{die} became d{fixed}")
        die = fixed
    armor = raw.get("armor_training")
    armor = getattr(armor, "value", armor)
    if armor not in ARMOR:
        return None, notes + [f"{name}: unknown armor training {armor}"]
    saves = [a for a in dict.fromkeys(raw.get("saving_throws") or []) if a in ABILITIES]
    if len(saves) != 2:
        return None, notes + [f"{name}: needs exactly two saves"]
    key = getattr(klass.get("key_ability"), "value", klass.get("key_ability"))
    primary = [a for a in dict.fromkeys(raw.get("primary_abilities") or []) if a in ABILITIES][:2]
    if key in ABILITIES and key not in primary:
        primary = [key] + primary[:1]
    try:
        scale = float(raw.get("pool_scale", 1.0))
    except (TypeError, ValueError):
        scale = 1.0
    if not 0.5 <= scale <= 1.5:
        notes.append(f"{name}: pool size x{scale:g} is outside 0.5-1.5, kept at x1")
        scale = 1.0
    return {"hit_die": die, "armor_training": armor, "saving_throws": saves,
            "primary_abilities": primary or [key or "STR"], "pool_scale": round(scale, 2)}, notes  # fmt: skip


def check_race(raw: dict[str, Any], name: str) -> tuple[dict[str, Any] | None, list[str]]:
    bonuses: dict[str, int] = {}
    for b in raw.get("ability_bonuses") or []:
        a = b.get("ability")
        if a in ABILITIES:
            try:
                bonuses[a] = bonuses.get(a, 0) + int(b.get("bonus", 0))
            except (TypeError, ValueError):
                continue
    if not bonuses or any(not -2 <= v <= 3 for v in bonuses.values()) or len(bonuses) > 3:
        return None, [f"{name}: ability changes must be 1-3 abilities, each -2 to +3"]
    total = sum(bonuses.values())
    if not 1 <= total <= 4:
        return None, [f"{name}: ability changes add up to {total:+d} (must be +1 to +4)"]
    try:
        speed = int(raw.get("speed", 30))
    except (TypeError, ValueError):
        speed = 30
    speed = max(20, min(40, 5 * round(speed / 5)))
    return {"ability_bonuses": [{"ability": a, "bonus": v} for a, v in bonuses.items() if v],
            "speed": speed}, []  # fmt: skip


def judge_classes(classes: dict[str, dict[str, Any]], roles: dict[str, str], n: int = 16) -> dict[str, Any]:
    """Simulated ordinary fights for each class with its own numbers (the active rulebook)."""
    t = sim.TARGETS
    failures: dict[str, list[str]] = {}
    wins: dict[str, float] = {}
    for name, nums in classes.items():
        role = roles[name]
        rates = []
        for rank in RANKS:
            r = sim.fights(role, rank, n=n, encounters=sim.ORDINARY, numbers=nums)
            rates.append(r["win"])
            miss = []
            if r["win"] < t["ordinary_win"]:
                miss.append(f"wins only {r['win']:.0%} of ordinary fights at rank {rank}")
            lo, hi = t["rounds"]
            if not lo <= r["rounds"] <= hi:
                miss.append(f"its fights last {r['rounds']:.1f} rounds at rank {rank}")
            if r["win"] and r["hp_left"] > t["hp_left"]:
                miss.append(f"is almost never hurt at rank {rank}")
            if miss:
                failures.setdefault(name, []).extend(miss)
        wins[name] = sum(rates) / len(rates)
    if wins:
        low = min(wins.values())
        for name, w in wins.items():
            if w - low > SPREAD:
                failures.setdefault(name, []).append(f"wins {w:.0%} on average, far above the weakest class ({low:.0%})")
    return {"failures": failures, "wins": {k: round(v, 2) for k, v in wins.items()}}


def settle(draft: dict[str, Any], classes: list[dict[str, Any]], races: list[dict[str, Any]]) -> dict[str, Any]:
    by_name = {c["name"].lower(): c for c in draft.get("classes") or []}
    out_c: dict[str, dict[str, Any]] = {}
    roles: dict[str, str] = {}
    notes: list[str] = []
    fell: list[str] = []
    for k in classes:
        raw = by_name.get(k["name"].lower())
        nums, why = check_class(raw, k) if raw else (None, [f"{k['name']}: no numbers"])
        notes += why
        if nums:
            out_c[k["name"]] = nums
            roles[k["name"]] = getattr(k.get("role"), "value", k.get("role")) or "hybrid"
        else:
            fell.append(k["name"])
    by_race = {r["name"].lower(): r for r in draft.get("races") or []}
    out_r: dict[str, dict[str, Any]] = {}
    for r in races:
        raw = by_race.get(r["name"].lower())
        nums, why = check_race(raw, r["name"]) if raw else (None, [f"{r['name']}: no numbers"])
        notes += why
        if nums:
            out_r[r["name"]] = nums
        else:
            fell.append(r["name"])
    verdict = judge_classes(out_c, roles)
    return {"classes": out_c, "races": out_r, "notes": notes, "fell": fell,
            "failures": verdict["failures"], "wins": verdict["wins"]}  # fmt: skip


def _lines(classes: list[dict[str, Any]], races: list[dict[str, Any]]) -> str:
    out = ["CLASSES (role; the standard template's numbers):"]
    for k in classes:
        role = getattr(k.get("role"), "value", k.get("role")) or "hybrid"
        t = apply_class_template({"role": role, "key_ability": k.get("key_ability")})
        out.append(f"- {k['name']} ({role}, key {getattr(k.get('key_ability'), 'value', k.get('key_ability'))}): "
                   f"standard d{t['hit_die']}, {t['armor_training']} armor, saves {'/'.join(t['saving_throws'])}")  # fmt: skip
    out.append("PEOPLES (standard: +2 to one ability, +1 to another, speed by size):")
    out += [f"- {r['name']} ({getattr(r.get('size'), 'value', r.get('size'))})" for r in races]
    return "\n".join(out)


async def write_numbers(
    llm: LLMService, store: WorldStore, classes: list[dict[str, Any]], races: list[dict[str, Any]], context: str, system: str
) -> dict[str, Any]:
    cached = store.get_meta("gen:fr_peoples")
    if cached is not None:
        return keep(store, settle(cached, classes, races), (store.get_world_meta(META) or {}).get("rounds", 0))
    # A rebuild (rebuild.py) keeps the numbers of the classes and peoples it keeps; only the
    # new ones are asked for.
    kept: dict[str, Any] = store.get_meta("part:fr_peoples") or {}
    have = {x["name"].lower() for key in ("classes", "races") for x in kept.get(key) or []}
    new_classes = [k for k in classes if k["name"].lower() not in have]
    new_races = [r for r in races if r["name"].lower() not in have]
    task = prompts.with_guidance(prompts.peoples_numbers_task(_lines(new_classes, new_races)), store.get_meta("guide:fr_peoples"))
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task},
    ]
    def with_kept(d: dict[str, Any]) -> dict[str, Any]:
        if not kept:
            return d
        return {key: list(kept.get(key) or []) + [x for x in d.get(key) or [] if x.get("name", "").lower() not in have]
                for key in ("classes", "races")}  # fmt: skip

    if kept and not new_classes and not new_races:
        draft = with_kept({})
    else:
        draft = with_kept((await llm.generate_json("worldgen", schemas.PeoplesNumbers, messages)).model_dump(mode="json"))
    result = settle(draft, classes, races)
    rounds = 0
    while (result["failures"] or result["fell"]) and rounds < REVISIONS:
        rounds += 1
        misses = [f"{k}: {'; '.join(v)}" for k, v in result["failures"].items()] + result["notes"]
        import json

        messages += [
            {"role": "assistant", "content": json.dumps(draft)},
            {"role": "user", "content": prompts.peoples_numbers_revise(misses)},
        ]
        draft = with_kept((await llm.generate_json("worldgen", schemas.PeoplesNumbers, messages)).model_dump(mode="json"))
        result = settle(draft, classes, races)
    store.set_meta("gen:fr_peoples", draft)
    store.set_meta("part:fr_peoples", None)
    return keep(store, result, rounds)


def keep(store: WorldStore, result: dict[str, Any], rounds: int) -> dict[str, Any]:
    """Classes still missing the targets use the template ("standard numbers")."""
    classes = {k: v for k, v in result["classes"].items() if k not in result["failures"]}
    fell = sorted(set(result["fell"]) | set(result["failures"]))
    book = {"classes": classes, "races": result["races"], "fell": fell, "notes": result["notes"],
            "failures": result["failures"], "wins": result["wins"], "rounds": rounds}  # fmt: skip
    store.set_world_meta(META, book)
    return book


def own(store: WorldStore, kind: str, name: str) -> dict[str, Any] | None:
    """A class's or people's free rein numbers (None: the template's)."""
    book = store.get_world_meta(META) or {}
    return (book.get("classes" if kind == "class" else "races") or {}).get(name)


def report_lines(store: WorldStore) -> list[str]:
    book = store.get_world_meta(META)
    if not book:
        return []
    lines = ["\n### Peoples and classes"]
    for name, n in book["classes"].items():
        lines.append(f"- **{name}**: d{n['hit_die']}, {n['armor_training']} armor, saves {'/'.join(n['saving_throws'])}, "
                     f"pool x{n['pool_scale']:g} (wins {book['wins'].get(name, 0):.0%} of simulated ordinary fights)")  # fmt: skip
    for name, n in book["races"].items():
        bon = ", ".join(f"{b['ability']} {b['bonus']:+d}" for b in n["ability_bonuses"])
        lines.append(f"- **{name}**: {bon}, speed {n['speed']}")
    if book["fell"]:
        lines.append("\n*Standard numbers for:* " + ", ".join(book["fell"]))
        for name, why in book["failures"].items():
            lines.append(f"  - {name}: {'; '.join(why[:3])}")
    if book.get("rounds"):
        lines.append(f"\nIt took {book['rounds']} round{'s' if book['rounds'] > 1 else ''} of revision.")
    return lines
