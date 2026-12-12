"""Rebuilding a world: keep the parts the player picks, make the rest again around them.

A rebuild makes a new world (the old one is left as it is) and starts it as if it had just
been created: no heroes, no story, no days passed, nothing the living world changed. What it
copies is the world as built, with the world editor's changes:

- every list a step made (peoples, classes, regions, factions, towns, places, plants,
  animals, foes, statuses, the starting town's people) can be kept whole, made again, or
  picked entry by entry; an entry left out is replaced by a new one (``part:<key>`` holds
  the kept ones, and the batch maker tops the list up as it does a stopped run);
- every step that makes one thing (the overview, the opening, the numbers, the names of
  materials, grind spots, bosses, relics) is kept or made again;
- some steps only make sense with what they were made for (grind spots are named for the
  map's spots), so they can only be kept when what they ``need`` is kept whole.

Kept things keep their names and words. A kept thing that points at something made again
(a kept town in a region that is made again) is moved to what now stands in its place:
the region in the same spot of the map, or the next new people or faction (``relink``).
Regions kept from a partly kept list keep their spots (``order_regions``), so the land
under a kept town stays where it was.

Then the normal world creation runs (pipeline.py), which skips what's cached and makes the
rest, with the player's instructions for each step (``guide:<step>``) and the review on,
stopping only at the steps that make something new.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from app.storage.world_store import WorldStore
from app.worldgen import batches, scale
from app.worldgen import schemas as sc
from app.worldgen.settings import WorldSettings

KEEP, REMAKE, PICK = "keep", "remake", "pick"
MODES = (KEEP, REMAKE, PICK)


class RebuildError(ValueError):
    """A rebuild that can't be done; the message says why."""


@dataclass(frozen=True)
class Part:
    key: str  # cached as gen:<key>
    step: str  # the pipeline step that makes it (for the review and the instructions)
    label: str
    item: type[BaseModel] | None = None  # one entry's schema, for lists
    list_key: str | None = None
    entity: str | None = None  # the entity kind it became, to read the editor's changes
    needs: tuple[str, ...] = ()  # parts that must be kept whole for this one to be kept
    when: Callable[[WorldSettings], bool] | None = None  # made only with this setting
    pickable: bool = True  # lists only: entries can be picked one by one
    count: str | None = None  # the settings count for the list (default: key)


def _free_rein(s: WorldSettings) -> bool:
    return s.has("free_rein")


MAP_PARTS = ("regions", "settlements", "points", "sites")

PARTS: list[Part] = [
    Part("overview", "overview", "World overview"),
    Part("races", "races", "Peoples", sc.Race, "races", "race"),
    Part("classes", "classes", "Classes", sc.CharClass, "classes", "class"),
    Part("regions", "regions", "Regions", sc.Region, "regions", "region"),
    Part("factions", "factions", "Factions", sc.Faction, "factions", "faction"),
    Part("settlements", "settlements", "Settlements", sc.Settlement, "settlements", "settlement"),
    Part("points", "points", "Ruins and dungeons", sc.PointOfInterest, "points", "poi"),
    Part("sites", "sites", "Farms, camps and shrines", sc.SiteName, "sites", needs=("regions",), pickable=False),
    Part("plants", "nature", "Plants", sc.PoolPlant, "plants"),
    Part("animals", "nature", "Animals", sc.PoolAnimal, "animals"),
    Part("foes", "nature", "Foes of the wilds", sc.PoolFoe, "foes"),
    Part("statuses", "statuses", "Invented statuses", sc.InventedStatus, "statuses", when=lambda s: s.invented_statuses),
    Part("rulebook", "rulebook", "The world's numbers (free rein)", when=_free_rein),
    Part("fr_peoples", "fr_peoples", "Numbers of peoples and classes", needs=("races", "classes", "rulebook"), when=_free_rein),
    Part("fr_foes", "fr_foes", "Numbers of foes", needs=("foes", "rulebook"), when=_free_rein),
    Part("opening", "opening", "Opening scene"),
    Part("npcs:0", "npcs", "Starting town's people", sc.NPC, "npcs", "npc", needs=("opening",)),
    Part("materials", "materials", "Materials and trades"),
    Part("skill_names", "materials", "Skill names", when=lambda s: s.skills == "generated"),
    Part("grind", "grind", "Grind spots", needs=MAP_PARTS),
    Part("bosses", "bosses", "World bosses", needs=MAP_PARTS),
    Part("relics", "relics", "Relics", needs=MAP_PARTS),
    Part("map", "map", "Hex map, with your painting", needs=MAP_PARTS),
    # Not world building: things the player made, carried over if ticked.
    Part("your_lore", "", "Codex entries you wrote", list_key="entries", pickable=True),
    Part("your_classes", "", "Classes you made", list_key="entries", pickable=True),
]  # fmt: skip
CARRY = ("your_lore", "your_classes")
CONTINENT = "continent:"  # a later continent, kept or made again whole: continent:<index>
BY_KEY = {p.key: p for p in PARTS}
LISTS = [p for p in PARTS if p.list_key]

# Which drafts hold a name of a thing from each list, and in which field.
REFS: dict[str, list[tuple[str, str]]] = {
    "races": [("settlements", "main_races"), ("npcs:0", "race")],
    "regions": [("factions", "home_region"), ("settlements", "region"), ("points", "region")],
    "factions": [("factions", "rivals"), ("settlements", "ruling_faction"), ("npcs:0", "faction")],
    "settlements": [("npcs:0", "settlement"), ("opening", "starting_settlement")],
}
MAP = "rebuild:map"  # the kept map, with the kind and name of everything on it
CARRIED = "rebuild:carry:"
GONE = "rebuild:gone"  # names of the old world that are gone -> what took their place (or None)
KEPT = "rebuild:kept"  # the names of the kept entries of each list, for the touch-up  # the player's own things, put back when the world is done
REUSE = ("fr_peoples", "fr_foes")  # free rein numbers: kept per entry when the rulebook is kept
SLOTS = "rebuild:slots"  # kept regions' places on the map, by name: their index in the old list
OLD = "rebuild:old:"  # old names of a list, to point kept things at what replaced them


# ---- reading the old world --------------------------------------------------------


def _norm(name: Any) -> str:
    return batches.norm(str(name or ""))


def _valid(item: type[BaseModel], data: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return item.model_validate(data).model_dump(mode="json")
    except ValidationError:
        return None


def _overlay(item: type[BaseModel], entry: dict[str, Any], mine: dict[str, Any], name: str) -> dict[str, Any]:
    """The step's entry with the editor's values on top, field by field: a field the editor
    holds in another shape (a region's foes with their numbers) keeps the step's value."""
    out = _valid(item, {**entry, "name": name}) or dict(entry)
    for k in item.model_fields:
        if k in mine and k != "name" and mine[k] != out.get(k):
            got = _valid(item, {**out, k: mine[k]})
            if got:
                out = got
    return out


def _first_continent(entity: dict[str, Any]) -> bool:
    d = entity.get("data") or {}
    return not d.get("continent") and not d.get("native") and d.get("created_by") != "player"


def _editor_history(store: WorldStore) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    """The world editor's last edit of each thing, and every name each thing has had."""
    last: dict[str, dict[str, Any]] = {}
    names: dict[str, set[str]] = {}
    for e in reversed(store.list_edits(limit=100000)):  # oldest first
        if e["action"] not in ("update", "create", "delete"):
            continue
        last[e["target"]] = e
        for snap in (e["before"], e["after"]):
            if isinstance(snap, dict) and snap.get("name"):
                names.setdefault(e["target"], set()).add(_norm(snap["name"]))
    return last, names


def _renames(store: WorldStore, last: dict[str, dict[str, Any]], names: dict[str, set[str]]) -> dict[str, str]:
    """Every old name of a thing the editor renamed -> its name now."""
    out: dict[str, str] = {}
    for target, edit in last.items():
        now = store.get_entity(target)
        if not now:
            continue
        for old in names.get(target, set()):
            if old != _norm(now["name"]):
                out[old] = now["name"]
    return out


def _rename(value: Any, renames: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [_rename(v, renames) for v in value]
    if isinstance(value, str) and _norm(value) in renames:
        return renames[_norm(value)]
    return value


# The links the world was built with, field by field (the step's name field <- the id the
# names were matched to). The ruler of a town is left out: wars change it during play.
ID_REFS: dict[str, list[tuple[str, str]]] = {
    "settlement": [("region", "region_id"), ("main_races", "race_ids")],
    "poi": [("region", "region_id")],
    "faction": [("home_region", "home_region_id")],
    "npc": [("race", "race_id"), ("settlement", "settlement_id"), ("faction", "faction_id")],
}


def _linked(store: WorldStore, ent: dict[str, Any]) -> dict[str, Any]:
    """The names a thing's links point at now: what the world was actually built with, so a
    name the model misspelt, or the editor changed since, reads right."""
    out: dict[str, Any] = {}
    for fld, id_key in ID_REFS.get(ent["kind"], []):
        ref = ent["data"].get(id_key)
        if isinstance(ref, list):
            got = [e["name"] for i in ref if (e := store.get_entity(i))]
            if got:
                out[fld] = got
        elif ref and (e := store.get_entity(ref)):
            out[fld] = e["name"]
    return out


def _ref(store: WorldStore, entity_id: str | None) -> list[str] | None:
    e = store.get_entity(entity_id) if entity_id else None
    return [e["kind"], e["name"]] if e else None


def _start_town(store: WorldStore) -> str | None:
    return (store.get_meta("opening") or {}).get("starting_settlement_id")


def drafts(store: WorldStore) -> dict[str, Any]:
    """Every part of the world as the steps made it, with the world editor's changes, and
    nothing play changed. For a world that never finished: the drafts as they are."""
    out: dict[str, Any] = {p.key: store.get_meta(f"gen:{p.key}") for p in PARTS}
    if store.get_meta("status") != "ready":
        return {k: v for k, v in out.items() if v is not None}
    last, names = _editor_history(store)
    renames = _renames(store, last, names)
    edited = {t for t, e in last.items() if e["action"] != "delete"}
    start = _start_town(store)
    for p in LISTS:
        gen = out.get(p.key)
        if not p.entity or gen is None:
            continue
        ents = [e for e in store.list_entities(p.entity) if _first_continent(e)]
        if p.entity == "poi":
            ents = [e for e in ents if not e["data"].get("site")]
        if p.entity == "npc":
            ents = [e for e in ents if e["data"].get("settlement_id") == start and not e["data"].get("stub")]
        by_name: dict[str, dict[str, Any]] = {}
        for e in ents:
            for n in names.get(e["id"], set()) | {_norm(e["name"])}:
                by_name.setdefault(n, e)
        used: set[str] = set()
        items: list[dict[str, Any]] = []
        for entry in gen[p.list_key]:
            ent = by_name.get(_norm(entry.get("name")))
            if ent is None or ent["id"] in used:
                continue  # removed in the editor (or never made: a duplicate name)
            used.add(ent["id"])
            if ent["id"] in edited:
                got = _overlay(p.item, entry, (last[ent["id"]]["after"] or {}).get("data") or {}, ent["name"])
            else:
                got = {k: _rename(v, renames) for k, v in entry.items()} | _linked(store, ent)
            items.append(got)
        for e in ents:  # made in the editor
            if e["id"] not in used and e["id"] in edited and last[e["id"]]["action"] == "create":
                got = _valid(p.item, {**((last[e["id"]]["after"] or {}).get("data") or {}), "name": e["name"]})
                if got:
                    items.append(got)
        out[p.key] = {**gen, p.list_key: items}
    if store.get_meta("map_built") and store.all_hexes():
        out["map"] = {"built": True}
    lore = [x for x in store.list_lore(include_undiscovered=True) if x["source"] in ("player", "expanded")]
    if lore:
        out["your_lore"] = {"entries": [{**x, "name": x["title"], "entity": _ref(store, x.get("entity_id"))} for x in lore]}
    mine = [e for e in store.list_entities("class") if (e.get("data") or {}).get("created_by") == "player"]
    if mine:
        out["your_classes"] = {"entries": [{"name": e["name"], "data": e["data"]} for e in mine]}
    ov = out.get("overview")
    if ov:  # the pantheon, as the editor left it
        gods = [e for e in store.list_entities("deity") if _first_continent(e)]
        mine = [_valid(sc.Deity, {**e["data"], "name": e["name"]}) for e in gods]
        out["overview"] = {**ov, "pantheon": [g for g in mine if g] or ov.get("pantheon", [])}
    return {k: v for k, v in out.items() if v is not None}


def _line(p: Part, x: dict[str, Any]) -> str:
    if p.key == "your_lore":
        return str(x.get("category") or "")
    bits = [x.get(k) for k in ("kind", "biome", "role", "region", "occupation", "like", "threat") if x.get(k)]
    return ", ".join(str(b) for b in bits[:2])


def options(store: WorldStore) -> dict[str, Any]:
    """What the Rebuild page shows: the old world's settings and every part with its
    entries, what it needs kept to be kept, and whether entries can be picked."""
    have = drafts(store)
    settings = store.get_meta("settings") or {}
    parts = []
    for p in PARTS:
        data = have.get(p.key)
        if data is None:
            continue
        entries = None
        if p.list_key:
            entries = [{"name": x.get("name", ""), "line": _line(p, x)} for x in data.get(p.list_key) or []]
        parts.append({
            "key": p.key, "step": p.step, "label": p.label, "needs": list(p.needs),
            "pickable": bool(p.list_key and p.pickable), "entries": entries,
        })  # fmt: skip
    for c in continents(store):
        parts.append({
            "key": f"{CONTINENT}{c['index']}", "step": "", "label": f"Continent {c['index'] + 1}: {c['name'] or 'not built yet'}",
            "needs": [], "pickable": False, "entries": None,
        })  # fmt: skip
    ov = store.get_meta("overview") or {}
    return {"name": ov.get("name") or store.get_meta("name_hint") or "", "settings": settings, "parts": parts}


def continents(store: WorldStore) -> list[dict[str, Any]]:
    """The old world's later continents that have anything made."""
    rows = store.get_world_meta("continents") or []
    return [c for c in rows if c.get("index", 0) > 0 and store.meta_keys(f"gen:c{c['index']}:")]


# ---- making the new world ---------------------------------------------------------


@dataclass
class Choice:
    mode: str = REMAKE
    keep: list[int] = field(default_factory=list)  # with PICK: indices of the entries kept
    instructions: str = ""
    reuse: bool = False  # made again, but what's kept keeps its numbers (fr_peoples, fr_foes)


def settle_choices(
    have: dict[str, Any], choices: dict[str, Choice], settings: WorldSettings, old: WorldSettings
) -> tuple[dict[str, Choice], list[str]]:
    """Each part's choice, with keeps that can't stand turned into remakes. Returns the
    choices and a note for each change."""
    notes: list[str] = []
    out: dict[str, Choice] = {}
    counts = settings.counts
    for p in PARTS:
        c = choices.get(p.key) or Choice()
        if c.mode not in MODES:
            raise RebuildError(f"{p.label}: choose keep, remake or pick")
        if p.key not in have or (p.when and not p.when(settings)):
            c = Choice(REMAKE, [], c.instructions)
        if c.mode == PICK:
            if not (p.list_key and p.pickable):
                raise RebuildError(f"{p.label} can only be kept or made again")
            n = len(have[p.key][p.list_key])
            keep = sorted({i for i in c.keep if 0 <= i < n})
            c = Choice(KEEP if len(keep) == n else PICK if keep else REMAKE, keep, c.instructions)
        if c.mode == KEEP:
            missing = [BY_KEY[k].label for k in p.needs if k in BY_KEY and not _whole(k, out, counts, old.counts)]
            if p.key == "sites" and counts["sites"] != old.counts["sites"]:
                missing.append("the same number of small sites")
            if p.key in ("grind", "bosses", "relics", "map") and settings.world_size != old.world_size:
                missing.append("the same world size")
            if p.key == "opening" and not _start_kept(have, out):
                missing.append("its starting town")
            if missing and p.key in REUSE and _whole("rulebook", out, counts, old.counts):
                notes.append(f"{p.label}: the kept ones keep their numbers, new ones get new numbers.")
                c = Choice(REMAKE, [], c.instructions, reuse=True)
            elif missing:
                notes.append(f"{p.label} will be made again: keeping it needs {', '.join(missing)} kept.")
                c = Choice(REMAKE, [], c.instructions)
        out[p.key] = c
    return out, notes


def _grows(p: Part, counts: dict[str, int], old_counts: dict[str, int]) -> bool:
    """The new settings ask for more of list ``p`` than the old world had: a kept list is
    topped up."""
    k = p.count or p.key
    return bool(p.list_key and p.pickable and k in counts and counts[k] > old_counts.get(k, 0))


def _whole(key: str, out: dict[str, Choice], counts: dict[str, int], old_counts: dict[str, int]) -> bool:
    """Part ``key`` is kept exactly as it was: kept whole, and not topped up to a larger count."""
    c = out.get(key) or Choice()
    return c.mode == KEEP and not _grows(BY_KEY[key], counts, old_counts)


def _start_kept(have: dict[str, Any], out: dict[str, Choice]) -> bool:
    start = _norm((have.get("opening") or {}).get("starting_settlement"))
    c = out.get("settlements") or Choice()
    towns = (have.get("settlements") or {}).get("settlements") or []
    if c.mode == KEEP:  # every town kept: the opening finds its town again (by name, or as it did before)
        return bool(towns)
    kept = [towns[i] for i in c.keep] if c.mode == PICK else []
    return any(_norm(t.get("name")) == start for t in kept)


def seed_world(
    old: WorldStore, new: WorldStore, settings: WorldSettings, choices: dict[str, Choice]
) -> list[str]:
    """Copy what's kept from ``old`` into the empty world ``new``, ready for the pipeline.
    Returns notes on keeps that had to become remakes."""
    have = drafts(old)
    old_settings = WorldSettings.model_validate(old.get_meta("settings"))
    asked = choices
    choices, notes = settle_choices(have, choices, settings, old_settings)
    kept_names: dict[str, list[str]] = {}
    counts = settings.counts
    for p in PARTS:
        c = choices[p.key]
        if p.key not in have:
            continue
        if c.instructions.strip():
            new.set_meta(f"guide:{p.step}", c.instructions.strip()[:2000])
        if c.mode == REMAKE:
            if p.list_key and p.key in have:
                new.set_meta(f"{OLD}{p.key}", [x.get("name", "") for x in have[p.key][p.list_key]])
            if c.reuse:
                _reuse_numbers(new, p.key, have, choices)
            continue
        data = have[p.key]
        if p.key == "map":
            new.set_meta(MAP, map_snapshot(old, old_settings))
            continue
        if not p.list_key:
            new.set_meta(f"gen:{p.key}", data)
            continue
        items = data[p.list_key]
        kept = items if c.mode == KEEP else [items[i] for i in c.keep]
        if p.key in CARRY:
            new.set_meta(f"{CARRIED}{p.key}", kept)
            continue
        kept_names.setdefault(p.key, [x.get("name", "") for x in kept])
        if c.mode == KEEP and not _grows(p, counts, old_settings.counts):
            new.set_meta(f"gen:{p.key}", data)
            continue
        new.set_meta(f"part:{p.key}", kept)
        new.set_meta(f"{OLD}{p.key}", [x.get("name", "") for x in items])
        if p.key == "regions":
            new.set_meta(SLOTS, {x["name"]: i for i, x in enumerate(items) if x in kept})
    for key in TOUCH_SINGLE:
        if choices[key].mode == KEEP and key in have:
            kept_names[key] = []
    new.set_meta(KEPT, kept_names)
    # Later continents kept whole: their drafts, so they're built again from them.
    for row in continents(old):
        k = row["index"]
        c = asked.get(f"{CONTINENT}{k}") or Choice()
        if c.mode == KEEP and k < settings.continents:
            for key in old.meta_keys(f"gen:c{k}:"):
                new.set_meta(key, old.get_meta(key))
        elif c.mode == KEEP:
            notes.append(f"Continent {k + 1} is left out: the new world has {settings.continents} continents.")
    # The same seeds, so kept regions and the map land where they were.
    for key in ("seed", "layout_seed"):
        value = old.get_meta(key)
        if value is not None and not (key == "seed" and settings.seed is not None):
            new.set_meta(key, value)
    # Steps kept whole need no review.
    steps: dict[str, list[str]] = {}
    for p in PARTS:
        if p.key in have and (not p.when or p.when(settings)):
            steps.setdefault(p.step, []).append(choices[p.key].mode)
    for step, modes in steps.items():
        if step and all(m == KEEP for m in modes) and not any(new.get_meta(f"part:{p.key}") for p in PARTS if p.step == step):
            new.set_meta(f"approved:{step}", True)
    new.set_meta("rebuilt_from", {"name": (old.get_meta("overview") or {}).get("name", ""), "at": time.time()})
    new.set_meta("rebuild_notes", notes)
    return notes


def kept_items(have: dict[str, Any], choices: dict[str, Choice], key: str) -> list[dict[str, Any]]:
    """The entries of list ``key`` that the rebuild keeps."""
    p, c = BY_KEY[key], choices.get(key) or Choice()
    items = (have.get(key) or {}).get(p.list_key or "") or []
    return items if c.mode == KEEP else [items[i] for i in c.keep] if c.mode == PICK else []


def _reuse_numbers(new: WorldStore, key: str, have: dict[str, Any], choices: dict[str, Choice]) -> None:
    """Free rein numbers for the kept classes, peoples and foes, so only new ones are asked for."""
    old = have.get(key) or {}

    def mine(entries: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by = {_norm(x.get("name")): x for x in entries}
        return [by[_norm(k.get("name"))] for k in kept if _norm(k.get("name")) in by]

    if key == "fr_peoples":
        part = {
            "classes": mine(old.get("classes") or [], kept_items(have, choices, "classes")),
            "races": mine(old.get("races") or [], kept_items(have, choices, "races")),
        }
        if part["classes"] or part["races"]:
            new.set_meta("part:fr_peoples", part)
    elif key == "fr_foes":
        kept = kept_items(have, choices, "foes")
        nums = mine(old.get("foes") or [], kept)
        if nums and len(nums) == len(kept):  # the kept foes come first in the new pool
            new.set_meta("part:fr_foes", nums)
            new.set_meta("part:fr_foes:at", len(kept))


# ---- during the run (called by the pipeline) ----------------------------------------


def free_slots(store: WorldStore, made: list[dict[str, Any]], k: int) -> list[int] | None:
    """The map places (indices into layout.spots) for the next ``k`` regions of a rebuild
    whose kept regions hold their old places. None outside a rebuild."""
    pins: dict[str, int] | None = store.get_meta(SLOTS)
    if not pins:
        return None
    held = set(pins.values())
    new_made = sum(1 for x in made if x.get("name") not in pins)
    free = [i for i in range(len(held) + new_made + k + max(held, default=0) + 1) if i not in held]
    return free[new_made : new_made + k]


def order_regions(store: WorldStore, regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put kept regions back at their old places in the list (which is the order spots are
    handed out in), new ones in the gaps."""
    pins: dict[str, int] | None = store.get_meta(SLOTS)
    if not pins:
        return regions
    n = len(regions)
    out: list[dict[str, Any] | None] = [None] * n
    late: list[dict[str, Any]] = []
    for r in regions:
        i = pins.get(r.get("name", ""))
        if i is not None and i < n and out[i] is None:
            out[i] = r
        else:
            late.append(r)
    fresh = [r for r in late if r.get("name") not in pins]
    pinned_late = [r for r in late if r.get("name") in pins]
    for i in range(n):
        if out[i] is None:
            out[i] = fresh.pop(0) if fresh else pinned_late.pop(0)
    store.set_meta(SLOTS, None)
    return [r for r in out if r is not None]


def relink(store: WorldStore, key: str, items: list[dict[str, Any]]) -> None:
    """After list ``key`` is made: kept things that named an entry of the old list that's
    gone now name what took its place (the same index for regions, so the same spot on the
    map; else the new entries in turn)."""
    old: list[str] | None = store.get_meta(f"{OLD}{key}")
    store.set_meta(f"{OLD}{key}", None)
    if not old:
        return
    now = {_norm(x.get("name")) for x in items}
    gone = store.get_meta(GONE) or {}
    for name in old:
        if name and _norm(name) not in now:
            gone[name] = None
    if key not in REFS:
        store.set_meta(GONE, gone)
        return
    fresh = [x["name"] for x in items if _norm(x.get("name")) not in {_norm(o) for o in old}]
    swap: dict[str, str] = {}
    for i, name in enumerate(old):
        if _norm(name) in now or not name:
            continue
        if key == "regions" and i < len(items):
            swap[_norm(name)] = items[i]["name"]
        elif fresh:
            swap[_norm(name)] = fresh[len(swap) % len(fresh)]
        elif items:
            swap[_norm(name)] = items[len(swap) % len(items)]["name"]
    for name in old:
        if _norm(name) in swap:
            gone[name] = swap[_norm(name)]
    store.set_meta(GONE, gone)
    if not swap:
        return
    for target, fld in REFS[key]:
        p = BY_KEY[target]
        for meta in (f"part:{target}", f"gen:{target}"):
            data = store.get_meta(meta)
            if data is None:
                continue
            entries = data if isinstance(data, list) else data.get(p.list_key) if p.list_key else [data]
            for x in entries or []:
                if isinstance(x, dict) and fld in x:
                    x[fld] = _rename(x[fld], swap)
            store.set_meta(meta, data)


def merge_people(store: WorldStore, made: dict[str, Any], count: int) -> dict[str, Any]:
    """The starting town's people: the kept ones first, then new ones up to ``count``."""
    kept: list[dict[str, Any]] | None = store.get_meta("part:npcs:0")
    if not kept:
        return made
    used = batches.Names([x.get("name", "") for x in kept])
    out = list(kept)
    for x in made.get("npcs") or []:
        if len(out) >= max(count, len(kept)):
            break
        if not used.clash(x.get("name", "")):
            used.add(x["name"])
            out.append(x)
    store.set_meta("part:npcs:0", None)
    return {**made, "npcs": out}


def remaining(slots: list[str], made: list[dict[str, Any]]) -> list[str]:
    """The share-out of towns (or places) over regions, minus what the made ones hold."""
    left = list(slots)
    for x in made:
        name = _norm(x.get("region"))
        for i, s in enumerate(left):
            if _norm(s) == name:
                del left[i]
                break
    return left


# ---- touching up kept words that name something gone ------------------------------------

TOUCH_SINGLE = ("overview", "opening")
LIST_SCHEMAS: dict[str, type[BaseModel]] = {
    "races": sc.RaceList, "classes": sc.ClassList, "regions": sc.RegionList, "factions": sc.FactionList,
    "settlements": sc.SettlementList, "points": sc.PointList, "plants": sc.PlantPool, "animals": sc.AnimalPool,
    "foes": sc.FoePool, "statuses": sc.StatusList, "npcs:0": sc.NPCList,
}  # fmt: skip
SINGLE_SCHEMAS: dict[str, type[BaseModel]] = {"overview": sc.WorldOverview, "opening": sc.Opening}
TOUCH_PER_CALL = 4


def _words(x: Any) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return " ".join(_words(v) for v in x)
    if isinstance(x, dict):
        return " ".join(_words(v) for k, v in x.items() if k != "name")
    return ""


def _mentions(x: dict[str, Any], gone: dict[str, str | None]) -> list[str]:
    import re

    text = _words(x)
    return [n for n in gone if len(n) >= 3 and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE)]


def _texts(orig: Any, new: Any) -> Any:
    """``orig`` with the words of ``new``: only text changes, never a name, number or choice."""
    if isinstance(orig, str) and isinstance(new, str):
        return new
    if isinstance(orig, dict) and isinstance(new, dict):
        return {k: (v if k == "name" or k not in new else _texts(v, new[k])) for k, v in orig.items()}
    if isinstance(orig, list) and isinstance(new, list) and len(orig) == len(new):
        return [_texts(a, b) for a, b in zip(orig, new)]
    return orig


def to_touch(store: WorldStore) -> list[tuple[str, list[int], list[str]]]:
    """What the touch-up would rewrite: (part, indices of its entries, the gone names they use)."""
    gone: dict[str, str | None] = store.get_meta(GONE) or {}
    kept: dict[str, list[str]] = store.get_meta(KEPT) or {}
    if not gone or not kept:
        return []
    out = []
    for key, names in kept.items():
        data = store.get_meta(f"gen:{key}")
        if data is None:
            continue
        if key in SINGLE_SCHEMAS:
            hits = _mentions(data, gone)
            if hits:
                out.append((key, [], hits))
            continue
        lk = BY_KEY[key].list_key or key
        mine = {_norm(n) for n in names}
        idx, hits = [], set()
        for i, x in enumerate(data.get(lk) or []):
            if _norm(x.get("name")) in mine and (h := _mentions(x, gone)):
                idx.append(i)
                hits |= set(h)
        if idx:
            out.append((key, idx, sorted(hits)))
    return out


async def touch_up(llm: Any, store: WorldStore, settings: WorldSettings, context: str) -> int:
    """Kept entries whose words name something that's gone (a remade region, an old faction)
    are rewritten by the model, changing only those mentions. Returns how many were changed."""
    from app.llm.structured import StructuredOutputError
    from app.worldgen import prompts

    gone: dict[str, str | None] = store.get_meta(GONE) or {}
    work = to_touch(store)
    changed = 0
    for key, idx, hits in work:
        lines = "; ".join(f"{n} (now {gone[n]})" if gone.get(n) else f"{n} (no longer exists)" for n in hits)
        task_head = (
            "These names are no longer part of this world: " + lines + ".\n"
            "Rewrite the entries below so they no longer mention them: use the new name where one is given, "
            "otherwise name something listed above that still exists, or leave the mention out. Change nothing "
            "else: keep every name, number and choice, and keep the words as close as you can.\n\n"
        )
        data = store.get_meta(f"gen:{key}")
        if key in SINGLE_SCHEMAS:
            chunks: list[list[int]] = [[]]
        else:
            chunks = [idx[i : i + TOUCH_PER_CALL] for i in range(0, len(idx), TOUCH_PER_CALL)]
        for chunk in chunks:
            import json

            lk = BY_KEY[key].list_key or key
            shown = data if key in SINGLE_SCHEMAS else {lk: [data[lk][i] for i in chunk]}
            messages = [
                {"role": "system", "content": prompts.system_prompt(settings)},
                {"role": "user", "content": f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task_head}"
                 f"ENTRIES:\n{json.dumps(shown, ensure_ascii=False)}"},
            ]  # fmt: skip
            schema = SINGLE_SCHEMAS.get(key) or LIST_SCHEMAS[key]
            try:
                reply = (await llm.generate_json("worldgen", schema, messages)).model_dump(mode="json")
            except StructuredOutputError:
                continue  # the old words stay; nothing breaks
            if key in SINGLE_SCHEMAS:
                data = _texts(data, reply)
                changed += 1
            else:
                back = [x for x in reply.get(lk) or [] if isinstance(x, dict)]
                got = {_norm(x.get("name")): x for x in back}
                for j, i in enumerate(chunk):
                    # By name; else by place in the reply.
                    new = got.get(_norm(data[lk][i].get("name"))) or (back[j] if j < len(back) else None)
                    if new:
                        data[lk][i] = _texts(data[lk][i], new)
                        changed += 1
            store.set_meta(f"gen:{key}", data)
    store.set_meta(GONE, None)
    store.set_meta(KEPT, None)
    return changed


# ---- the kept map -------------------------------------------------------------------


def map_snapshot(old: WorldStore, settings: WorldSettings) -> dict[str, Any]:
    """The starting continent's hexes and roads, with the kind and name of every region and
    feature on them (the new world's things get new ids)."""
    from app.worldgen.hexmap import MAP_SIZES

    cols, rows = MAP_SIZES.get(settings.world_size, MAP_SIZES["medium"])
    hexes = [h for h in old.all_hexes() if h["col"] < cols and h["row"] < rows]
    refs: dict[str, list[str]] = {}
    for h in hexes:
        for key in ("region_id", "feature_id"):
            if h.get(key) and h[key] not in refs and (r := _ref(old, h[key])):
                refs[h[key]] = r
    roads = [r for r in old.load_map()["roads"] if r["from_id"] in refs and r["to_id"] in refs]
    return {"hexes": hexes, "roads": roads, "refs": refs, "size": [cols, rows]}


def restore_map(store: WorldStore, ids: dict[str, dict[str, str]]) -> bool:
    """Lay the kept map back down under the new world's things. False if there's none to
    keep (or it no longer fits), and the map is drawn as usual."""
    from app.worldgen.hexmap import REVEAL_RADIUS, reveal_around

    snap = store.get_meta(MAP)
    store.set_meta(MAP, None)
    if not snap:
        return False
    names = {kind: {_norm(n): i for n, i in got.items()} for kind, got in ids.items()}

    def now(old_id: str | None) -> str | None:
        ref = snap["refs"].get(old_id or "")
        return names.get(ref[0], {}).get(_norm(ref[1])) if ref else None

    hexes, where = [], {}
    for h in snap["hexes"]:
        h = {**h, "region_id": now(h.get("region_id")), "feature_id": now(h.get("feature_id"))}
        if h["feature_id"]:
            where[h["feature_id"]] = (h["col"], h["row"])
        hexes.append(h)
    opening = store.get_meta("opening") or {}
    start_id = opening.get("starting_settlement_id")
    if start_id not in where:
        return False
    roads = [{**r, "from_id": now(r["from_id"]), "to_id": now(r["to_id"])} for r in snap["roads"]]
    store.save_map(hexes, [r for r in roads if r["from_id"] and r["to_id"]])
    for fid, (c, r) in where.items():
        ent = store.get_entity(fid)
        if ent:
            store.put_entity(ent["kind"], ent["name"], {**ent["data"], "hex": [c, r]}, fid)
    cols, rows = snap["size"]
    start = where[start_id]
    store.set_meta("map_size", {"cols": cols, "rows": rows})
    store.set_meta("start", {"settlement_id": start_id, "hex": list(start)})
    store.set_meta("party", {"hex": list(start)})
    store.set_meta("revealed", reveal_around((cols, rows), start, REVEAL_RADIUS))
    return True


# ---- the player's own things ----------------------------------------------------------


def carry_over(store: WorldStore) -> None:
    """Put back the codex entries and classes the player made in the old world (when the
    new world is done, so the codex they join is built)."""
    lore = store.get_meta(f"{CARRIED}your_lore") or []
    for x in lore:
        entry = {k: v for k, v in x.items() if k not in ("name", "entity")}
        ref = x.get("entity")
        entry["entity_id"] = None
        if ref:
            match = [e for e in store.list_entities(ref[0]) if _norm(e["name"]) == _norm(ref[1])]
            if not match:
                continue  # about something that isn't in the new world
            entry["entity_id"] = match[0]["id"]
            for old in store.list_lore(include_undiscovered=True):
                if old.get("entity_id") == entry["entity_id"] and old["source"] == "generated":
                    store.delete_lore(old["id"])  # the player's version replaces it
        store.put_lore_row(entry)
    for x in store.get_meta(f"{CARRIED}your_classes") or []:
        if not any(_norm(e["name"]) == _norm(x["name"]) for e in store.list_entities("class")):
            store.put_entity("class", x["name"], x["data"])
    store.set_meta(f"{CARRIED}your_lore", None)
    store.set_meta(f"{CARRIED}your_classes", None)


__all__ = ["PARTS", "Choice", "RebuildError", "options", "seed_world", "drafts", "scale"]
