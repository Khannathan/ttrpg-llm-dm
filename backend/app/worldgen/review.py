"""Reviewing world creation one step at a time.

With the world setting "Review each step" on, the pipeline (pipeline.py) stops after each
step it can show the player and waits. At a stop the player can:

- edit any field of what the step made (``save``),
- have chosen entries rewritten with their own instructions (``rewrite``),
- add an entry by describing it (``add``) or remove one (``remove``),
- have the whole step made again, with instructions (``redo``),
- re-roll the map, or paint it with the editor's tools (the map step),
- go back to an earlier step (``go_back``), redoing or keeping the steps after it,
- and continue (``approve``), or turn reviewing off and let the rest run on its own.

Everything a step makes is cached as ``gen:<key>`` in the world's meta before anything is
built from it, so the review works on those drafts directly: the next run of the pipeline
reads them, and the map and codex are built from whatever the player left. Changing a step
that comes before the map clears the "map built" flag, so the map is drawn again from the
new content; once past the map, the player's paint is kept.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.llm.structured import LLMService
from app.llm.structured import job as llm_job
from app.storage.world_store import WorldStore
from app.worldgen import census, prompts
from app.worldgen import schemas as sc
from app.worldgen.pipeline import MAP_BUILT, STEPS, WorldGenerator
from app.worldgen.settings import WorldSettings


class ReviewError(ValueError):
    """Something the player asked for that can't be done; the message says why."""


@dataclass(frozen=True)
class Part:
    """One thing a step made, as it's cached: ``gen:<key>``."""

    key: str  # the cache key after "gen:"
    label: str
    schema: type[BaseModel]
    list_key: str | None = None  # the entries' list, for steps that make several things
    can_add: bool = True  # entries can be added and removed (not for fixed counts)


# The steps a player can stop at, in pipeline order, with what each made.
PARTS: dict[str, list[Part]] = {
    "overview": [Part("overview", "The world", sc.WorldOverview)],
    "races": [Part("races", "Peoples", sc.RaceList, "races")],
    "classes": [Part("classes", "Classes", sc.ClassList, "classes")],
    "regions": [Part("regions", "Regions", sc.RegionList, "regions")],
    "factions": [Part("factions", "Factions", sc.FactionList, "factions")],
    "settlements": [Part("settlements", "Settlements", sc.SettlementList, "settlements")],
    "points": [Part("points", "Places of interest", sc.PointList, "points")],
    "sites": [Part("sites", "Small sites", sc.SiteNames, "sites", can_add=False)],
    "nature": [
        Part("plants", "Plants", sc.PlantPool, "plants"),
        Part("animals", "Animals", sc.AnimalPool, "animals"),
        Part("foes", "Foes of the wilds", sc.FoePool, "foes"),
    ],
    "statuses": [Part("statuses", "Statuses", sc.StatusList, "statuses")],
    "rulebook": [Part("rulebook", "The world's numbers", sc.Rulebook, "numbers", can_add=False)],
    "fr_peoples": [Part("fr_peoples", "Numbers of peoples and classes", sc.PeoplesNumbers)],
    "fr_foes": [Part("fr_foes", "Numbers of foes", sc.FoeNumbersList, "foes", can_add=False)],
    "opening": [Part("opening", "The opening", sc.Opening)],
    "npcs": [Part("npcs:0", "People of the starting town", sc.NPCList, "npcs")],
    "materials": [
        Part("materials", "Materials", sc.MaterialList),
        Part("skill_names", "Skill names", sc.SkillNames, "skills", can_add=False),
    ],
    "map": [],
    "grind": [Part("grind", "Grind spots", sc.GrindNames, "spots", can_add=False)],
    "bosses": [Part("bosses", "Great foes", sc.BossNames, "bosses", can_add=False)],
    "relics": [Part("relics", "Relics", sc.RelicWords)],
}
ORDER = list(PARTS)
LABELS = {
    "overview": "World overview",
    "races": "Peoples",
    "classes": "Classes",
    "regions": "Regions",
    "factions": "Factions",
    "settlements": "Settlements",
    "points": "Ruins and dungeons",
    "sites": "Farms, camps and shrines",
    "nature": "Plants, animals and foes",
    "statuses": "Invented statuses",
    "rulebook": "Free rein numbers",
    "fr_peoples": "Peoples' and classes' numbers",
    "fr_foes": "Foes' numbers",
    "opening": "Opening scene",
    "npcs": "Starting town's people",
    "materials": "Materials and trades",
    "map": "Hex map",
    "grind": "Grind spots",
    "bosses": "World bosses",
    "relics": "Relics",
}
# What each step's model saw of the world, for rewrites and additions.
CONTEXT: dict[str, tuple[str, ...]] = {
    "races": ("overview",),
    "classes": ("overview", "races"),
    "regions": ("overview", "races"),
    "factions": ("overview", "races", "regions"),
    "settlements": ("overview", "races", "regions", "factions"),
    "points": ("overview", "regions", "factions"),
    "sites": ("overview", "regions"),
    "nature": ("overview", "regions"),
    "statuses": ("overview", "races", "classes"),
    "rulebook": ("overview", "races", "classes"),
    "fr_peoples": ("overview", "races", "classes"),
    "fr_foes": ("overview", "regions"),
    "npcs": ("overview", "factions", "settlements"),
    "materials": ("overview", "regions"),
    "grind": ("overview", "regions"),
    "bosses": ("overview", "regions"),
    "relics": ("overview", "regions"),
}
MAP_AT = ORDER.index("map")
assert set(ORDER) <= {k for k, _ in STEPS}


# ---- reading ------------------------------------------------------------------------


def current(store: WorldStore) -> str | None:
    review = store.get_meta("review") or {}
    step = review.get("step")
    return step if store.get_meta("status") == "review" and step in PARTS else None


def _require(store: WorldStore, step: str | None = None) -> str:
    at = current(store)
    if at is None:
        raise ReviewError("This world isn't waiting for a review")
    if step is not None and step != at:
        raise ReviewError(f"The review is at {LABELS[at]}, not {LABELS.get(step, step)}")
    return at


def _part(step: str, key: str) -> Part:
    for p in PARTS[step]:
        if p.key == key:
            return p
    raise ReviewError(f"{LABELS[step]} has nothing called {key!r}")


def _enum_options(schema: dict[str, Any]) -> dict[str, list[str]]:
    """Every enum in a JSON schema by its name, for the form's drop-downs."""
    return {name: d["enum"] for name, d in (schema.get("$defs") or {}).items() if "enum" in d}


def load_state(store: WorldStore) -> dict[str, Any]:
    """What the steps made so far, in the shape ``prompts.brief`` reads."""
    st: dict[str, Any] = {}
    for key in ("overview", "races", "classes", "regions", "factions", "settlements", "points", "opening"):
        data = store.get_meta(f"gen:{key}")
        if data is not None:
            st[key] = data
    npcs = store.get_meta("gen:npcs:0")
    if npcs is not None:
        st["npcs"] = npcs
    return st


def view(store: WorldStore) -> dict[str, Any]:
    """The review as the page shows it: where it is, every step, and the current drafts."""
    step = _require(store)
    at = ORDER.index(step)
    settings = store.get_meta("settings") or {}
    parts = []
    for p in PARTS[step]:
        data = store.get_meta(f"gen:{p.key}")
        if data is None:
            continue  # e.g. skill names in a world with the standard skills
        schema = p.schema.model_json_schema()
        item_min = 0
        if p.list_key:
            item_min = int(schema["properties"][p.list_key].get("minItems", 0))
        parts.append(
            {
                "key": p.key,
                "label": p.label,
                "data": data,
                "list": p.list_key,
                "can_add": p.can_add,
                "min_items": item_min,
                "schema": schema,
                "enums": _enum_options(schema),
            }
        )
    return {
        "step": step,
        "label": LABELS[step],
        "index": at,
        "total": len(ORDER),
        "steps": [
            {"key": k, "label": LABELS[k], "state": "done" if i < at else "current" if i == at else "later"}
            for i, k in enumerate(ORDER)
            if (k != "statuses" or settings.get("invented_statuses", True))
            and (k not in ("rulebook", "fr_peoples", "fr_foes") or "free_rein" in (settings.get("addons") or []))
        ],
        "checks": _status_checks(store) if step == "statuses" else None,
        "census": census.from_drafts(store) if at >= ORDER.index("regions") else None,
        "balance": _balance(store) if step == "rulebook" else _peoples_balance(store) if step == "fr_peoples" else None,
        "parts": parts,
        "map": step == "map",
        "guidance": store.get_meta(f"guide:{step}") or "",
        "reviewing": bool(settings.get("review_steps")),
    }


def _status_checks(store: WorldStore) -> dict[str, Any]:
    """What the game makes of the drafted statuses: each one's rules in its words, and what
    its checks dropped or changed."""
    from app.play.cards import statuses as cst
    from app.worldgen.statuses import _flat

    raws = [_flat(x) for x in (store.get_meta("gen:statuses") or {}).get("statuses", [])]
    defs, notes = cst.check_all(raws)
    kept = [{"name": d["name"], "like": d["like"], "text": d["text"], "price": d["price"]} for d in defs]
    return {"kept": kept, "notes": notes}


def _balance(store: WorldStore) -> dict[str, Any]:
    """The drafted rulebook as the game judges it now (bounds, then simulated fights)."""
    from app.worldgen import freerein

    draft = store.get_meta("gen:rulebook") or {}
    r = freerein.settle(draft)
    book = store.get_world_meta("rulebook") or {}
    return {"ok": r["ok"], "failures": r["failures"], "notes": r["notes"], "rounds": book.get("rounds", 0),
            "opinion": book.get("opinion"), "labels": freerein.LABELS}  # fmt: skip


def _peoples_balance(store: WorldStore) -> dict[str, Any]:
    """The drafted class and people numbers as the game judges them now."""
    from app.worldgen import fr_peoples

    st = load_state(store)
    r = fr_peoples.settle(store.get_meta("gen:fr_peoples") or {}, st["classes"]["classes"], st["races"]["races"])
    failures = [f"{k}: {'; '.join(v)}" for k, v in r["failures"].items()]
    book = store.get_world_meta(fr_peoples.META) or {}
    return {"ok": not failures and not r["fell"], "failures": failures, "notes": r["notes"],
            "rounds": book.get("rounds", 0), "opinion": None, "labels": {}}  # fmt: skip


# ---- changing a step's drafts ---------------------------------------------------------


def _changed(store: WorldStore, step: str) -> None:
    """A draft changed: anything built from it has to be built again."""
    if ORDER.index(step) < MAP_AT:
        store.set_meta(MAP_BUILT, None)


def _validate(p: Part, data: Any) -> dict[str, Any]:
    try:
        return p.schema.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ReviewError(f"{where}: {first['msg']}") from exc


def save(store: WorldStore, part_key: str, data: Any) -> dict[str, Any]:
    """The player's own edits to a part, checked against its shape."""
    step = _require(store)
    p = _part(step, part_key)
    store.set_meta(f"gen:{p.key}", _validate(p, data))
    _changed(store, step)
    return view(store)


def remove(store: WorldStore, part_key: str, index: int) -> dict[str, Any]:
    step = _require(store)
    p = _part(step, part_key)
    if not p.list_key or not p.can_add:
        raise ReviewError(f"{p.label} have a fixed number of entries")
    data = store.get_meta(f"gen:{p.key}")
    items = list(data[p.list_key])
    least = int(p.schema.model_json_schema()["properties"][p.list_key].get("minItems", 0))
    if not 0 <= index < len(items):
        raise ReviewError("No such entry")
    if len(items) - 1 < max(1, least):
        raise ReviewError(f"{p.label} need at least {max(1, least)}")
    items.pop(index)
    store.set_meta(f"gen:{p.key}", {**data, p.list_key: items})
    _changed(store, step)
    return view(store)


def _messages(store: WorldStore, settings: WorldSettings, step: str, task: str) -> list[dict[str, str]]:
    context = prompts.brief(load_state(store), include=CONTEXT.get(step, ("overview",)))
    content = f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task
    return [
        {"role": "system", "content": prompts.system_prompt(settings)},
        {"role": "user", "content": content},
    ]


def _names(items: list[Any]) -> list[str]:
    return [str(i.get("name")) for i in items if isinstance(i, dict) and i.get("name")]


async def rewrite(
    llm: LLMService,
    store: WorldStore,
    settings: WorldSettings,
    part_key: str,
    indices: list[int],
    instructions: str = "",
) -> dict[str, Any]:
    """Rewrite chosen entries of a part with the world model; the others stay as they are.
    If the model gives back fewer than asked, the rest keep their old text."""
    step = _require(store)
    p = _part(step, part_key)
    if not p.list_key:
        raise ReviewError(f"{p.label} is one piece: redo the step to rewrite it")
    data = store.get_meta(f"gen:{p.key}")
    items = list(data[p.list_key])
    picked = sorted({i for i in indices if 0 <= i < len(items)})
    if not picked:
        raise ReviewError("Pick at least one entry to rewrite")
    others = [n for i, n in enumerate(_names(items)) if i not in picked]
    task = (
        f"The player is reviewing this world's {p.label.lower()} and wants these entries rewritten:\n"
        f"{json.dumps([items[i] for i in picked], ensure_ascii=False)}\n\n"
        + (f"The player's instructions: {instructions.strip()}\n\n" if instructions.strip() else "")
        + (f"Keep clear of these other entries' names: {', '.join(others)}.\n" if others else "")
        + f"Write exactly {len(picked)} replacement entr{'y' if len(picked) == 1 else 'ies'}, in the same order, "
        f"in the {p.list_key!r} list. Keep them consistent with everything already established."
    )
    with llm_job("worldgen"):
        out = (await llm.generate_json("worldgen", p.schema, _messages(store, settings, step, task))).model_dump(mode="json")
    fresh = out.get(p.list_key) or []
    for i, new in zip(picked, fresh):
        items[i] = new
    store.set_meta(f"gen:{p.key}", _validate(p, {**data, p.list_key: items}))
    _changed(store, step)
    return view(store)


async def add(
    llm: LLMService, store: WorldStore, settings: WorldSettings, part_key: str, description: str
) -> dict[str, Any]:
    """One new entry, written by the world model from the player's description."""
    step = _require(store)
    p = _part(step, part_key)
    if not p.list_key or not p.can_add:
        raise ReviewError(f"{p.label} have a fixed number of entries")
    if not description.strip():
        raise ReviewError("Describe what to add")
    data = store.get_meta(f"gen:{p.key}")
    items = list(data[p.list_key])
    task = (
        f"Add one new entry to this world's {p.label.lower()}. The player describes it as: {description.strip()}\n"
        + (f"Don't reuse these names: {', '.join(_names(items))}.\n" if items else "")
        + f"Reply with the {p.list_key!r} list holding just the one new entry, consistent with everything established."
    )
    with llm_job("worldgen"):
        out = (await llm.generate_json("worldgen", p.schema, _messages(store, settings, step, task))).model_dump(mode="json")
    fresh = out.get(p.list_key) or []
    if not fresh:
        raise ReviewError("The model didn't write an entry; try again")
    items.append(fresh[0])
    store.set_meta(f"gen:{p.key}", _validate(p, {**data, p.list_key: items}))
    _changed(store, step)
    return view(store)


def redo(store: WorldStore, instructions: str = "") -> str:
    """Throw the current step's drafts away so the next run makes them again, with the
    player's instructions. Returns the step; the caller starts the run."""
    step = _require(store)
    if step == "map":
        raise ReviewError("Re-roll the map instead")
    for p in PARTS[step]:
        store.set_meta(f"gen:{p.key}", None)
    store.set_meta(f"guide:{step}", instructions.strip() or None)
    _changed(store, step)
    return step


def go_back(store: WorldStore, to_step: str, redo_later: bool) -> dict[str, Any]:
    """Stop at an earlier step again. Every step from there on needs approving again;
    with ``redo_later`` the later steps' drafts are thrown away and made afresh."""
    step = _require(store)
    if to_step not in PARTS or ORDER.index(to_step) > ORDER.index(step):
        raise ReviewError("You can only go back to a step that's done")
    start = ORDER.index(to_step)
    for k in ORDER[start:]:
        store.set_meta(f"approved:{k}", None)
    if redo_later:
        for k in ORDER[start + 1 :]:
            for p in PARTS[k]:
                store.set_meta(f"gen:{p.key}", None)
        if start < MAP_AT:
            store.set_meta(MAP_BUILT, None)
    store.set_meta("review", {"step": to_step})
    return view(store)


def reroll_map(llm: LLMService, store: WorldStore, settings: WorldSettings) -> dict[str, Any]:
    """Draw the map again from a new seed: same regions and places, a new layout."""
    _require(store, "map")
    seed = random.randrange(2**31)
    store.set_meta("seed", seed)
    gen = WorldGenerator(llm, store, settings)
    gen.seed = seed
    gen.state = load_state(store)
    gen.build_map(gen.assemble())
    return view(store)


def approve(store: WorldStore, stop_reviewing: bool = False) -> str:
    """The player is happy with this step. Returns it; the caller resumes the run."""
    step = _require(store)
    store.set_meta(f"approved:{step}", True)
    if stop_reviewing:
        settings = store.get_meta("settings") or {}
        store.set_meta("settings", {**settings, "review_steps": False})
    store.set_meta("status", "generating")
    return step
