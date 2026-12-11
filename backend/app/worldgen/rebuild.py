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
]  # fmt: skip
BY_KEY = {p.key: p for p in PARTS}
LISTS = [p for p in PARTS if p.list_key]

# Which drafts hold a name of a thing from each list, and in which field.
REFS: dict[str, list[tuple[str, str]]] = {
    "races": [("settlements", "main_races"), ("npcs:0", "race")],
    "regions": [("factions", "home_region"), ("settlements", "region"), ("points", "region")],
    "factions": [("factions", "rivals"), ("settlements", "ruling_faction"), ("npcs:0", "faction")],
    "settlements": [("npcs:0", "settlement"), ("opening", "starting_settlement")],
}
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
    ov = out.get("overview")
    if ov:  # the pantheon, as the editor left it
        gods = [e for e in store.list_entities("deity") if _first_continent(e)]
        mine = [_valid(sc.Deity, {**e["data"], "name": e["name"]}) for e in gods]
        out["overview"] = {**ov, "pantheon": [g for g in mine if g] or ov.get("pantheon", [])}
    return {k: v for k, v in out.items() if v is not None}


def _line(p: Part, x: dict[str, Any]) -> str:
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
    ov = store.get_meta("overview") or {}
    return {"name": ov.get("name") or store.get_meta("name_hint") or "", "settings": settings, "parts": parts}


# ---- making the new world ---------------------------------------------------------


@dataclass
class Choice:
    mode: str = REMAKE
    keep: list[int] = field(default_factory=list)  # with PICK: indices of the entries kept
    instructions: str = ""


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
            if p.key in ("grind", "bosses", "relics") and settings.world_size != old.world_size:
                missing.append("the same world size")
            if p.key == "opening" and not _start_kept(have, out):
                missing.append("its starting town")
            if missing:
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
    kept = towns if c.mode == KEEP else [towns[i] for i in c.keep] if c.mode == PICK else []
    return any(_norm(t.get("name")) == start for t in kept)


def seed_world(
    old: WorldStore, new: WorldStore, settings: WorldSettings, choices: dict[str, Choice]
) -> list[str]:
    """Copy what's kept from ``old`` into the empty world ``new``, ready for the pipeline.
    Returns notes on keeps that had to become remakes."""
    have = drafts(old)
    old_settings = WorldSettings.model_validate(old.get_meta("settings"))
    choices, notes = settle_choices(have, choices, settings, old_settings)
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
            continue
        data = have[p.key]
        if not p.list_key:
            new.set_meta(f"gen:{p.key}", data)
            continue
        items = data[p.list_key]
        kept = items if c.mode == KEEP else [items[i] for i in c.keep]
        if c.mode == KEEP and not _grows(p, counts, old_settings.counts):
            new.set_meta(f"gen:{p.key}", data)
            continue
        new.set_meta(f"part:{p.key}", kept)
        new.set_meta(f"{OLD}{p.key}", [x.get("name", "") for x in items])
        if p.key == "regions":
            new.set_meta(SLOTS, {x["name"]: i for i, x in enumerate(items) if x in kept})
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
        if all(m == KEEP for m in modes) and not any(new.get_meta(f"part:{p.key}") for p in PARTS if p.step == step):
            new.set_meta(f"approved:{step}", True)
    new.set_meta("rebuilt_from", {"name": (old.get_meta("overview") or {}).get("name", ""), "at": time.time()})
    new.set_meta("rebuild_notes", notes)
    return notes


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
    if not old or key not in REFS:
        return
    now = {_norm(x.get("name")) for x in items}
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


__all__ = ["PARTS", "Choice", "RebuildError", "options", "seed_world", "drafts", "scale"]
