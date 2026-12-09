"""Painting the map: terrain, regions, roads, and moving or adding places.

Plain code, no model calls. Each stroke is one logged edit holding the cells, places and
roads it replaced, so it can be undone.
"""

from __future__ import annotations


from typing import Any

from app.editor import edit
from app.editor.fields import EditError
from app.storage.world_store import WorldStore
from app.worldgen.hexmap import WATER as hexmap_water
from app.worldgen.hexmap import TERRAINS, HexMap, _route, reveal_around

WATER = set(hexmap_water)
ELEVATION = {"ocean": 0.15, "shallows": 0.28, "lake": 0.3, "river": 0.35, "mountains": 0.85, "hills": 0.6}
MAX_BRUSH = 3


def _size(store: WorldStore) -> tuple[int, int]:
    s = store.get_meta("map_size")
    if not s:
        raise EditError("This world has no map yet")
    return s["cols"], s["rows"]


def _cells(store: WorldStore, center: list[int], brush: int) -> list[tuple[int, int]]:
    size = _size(store)
    c, r = int(center[0]), int(center[1])
    if not (0 <= c < size[0] and 0 <= r < size[1]):
        raise EditError("That's off the map")
    return [tuple(h) for h in reveal_around(size, (c, r), max(0, min(MAX_BRUSH, brush)))]


def _snap(store: WorldStore, ids: list[str]) -> list[dict[str, Any]]:
    return [{"id": e["id"], "kind": e["kind"], "name": e["name"], "data": e["data"]} for i in ids if (e := store.get_entity(i))]


def _commit(
    store: WorldStore,
    label: str,
    before_cells: list[dict[str, Any]],
    after_cells: list[dict[str, Any]],
    entities_before: list[dict[str, Any]] | None = None,
    roads_before: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    store.put_hexes(after_cells)
    ids = [e["id"] for e in entities_before or []]
    after = {
        "cells": after_cells,
        "entities": _snap(store, ids),
        "roads": store.load_map()["roads"] if roads_before is not None else None,
    }
    before = {"cells": before_cells, "entities": entities_before or [], "roads": roads_before}
    edit_id = store.log_edit("map", "map", label, before, after)
    return {"edit_id": edit_id, "changed": len(after_cells)}


def write_cells(store: WorldStore, state: dict[str, Any], label: str) -> dict[str, Any]:
    """Put cells, places and roads back as ``state`` has them (undo), logging the reverse."""
    cells = state.get("cells") or []
    now_cells = store.get_hexes([(h["col"], h["row"]) for h in cells])
    now_entities = _snap(store, [e["id"] for e in state.get("entities") or []])
    now_roads = store.load_map()["roads"] if state.get("roads") is not None else None
    store.put_hexes(cells)
    for e in state.get("entities") or []:
        store.put_entity(e["kind"], e["name"], e["data"], entity_id=e["id"])
        edit.refresh_lore(store, store.get_entity(e["id"]))
    if state.get("roads") is not None:
        store.set_roads(state["roads"])
    edit_id = store.log_edit(
        "map", "map", label, {"cells": now_cells, "entities": now_entities, "roads": now_roads}, state
    )
    return {"edit_id": edit_id, "changed": len(cells)}


def paint(store: WorldStore, center: list[int], brush: int, terrain: str | None = None, region_id: str | None = None) -> dict[str, Any]:
    if terrain is None and region_id is None:
        raise EditError("Pick a terrain or a region to paint")
    if terrain is not None and terrain not in TERRAINS:
        raise EditError(f"Unknown terrain {terrain}")
    if region_id is not None:
        r = store.get_entity(region_id)
        if not r or r["kind"] != "region":
            raise EditError("Pick a region that exists")
    before = store.get_hexes(_cells(store, center, brush))
    after = []
    for h in before:
        if terrain in WATER and h["feature_id"]:
            continue  # places stay on dry land
        new = dict(h)
        if terrain is not None:
            new["terrain"] = terrain
            new["elevation"] = ELEVATION.get(terrain, max(0.35, min(0.55, h["elevation"])))
            if terrain in WATER:
                new["road"] = False
        if region_id is not None and h["terrain"] not in WATER:
            new["region_id"] = region_id
        if new != h:
            after.append(new)
    if not after:
        return {"edit_id": None, "changed": 0}
    what = terrain or store.get_entity(region_id)["name"]
    changed = {(h["col"], h["row"]) for h in after}
    return _commit(store, f"Painted {what}", [h for h in before if (h["col"], h["row"]) in changed], after)


def _land_free(store: WorldStore, hex_: list[int], moving: str | None = None) -> dict[str, Any]:
    cells = store.get_hexes([(int(hex_[0]), int(hex_[1]))])
    if not cells:
        raise EditError("That's off the map")
    cell = cells[0]
    if cell["terrain"] in WATER:
        raise EditError("Places have to be on land")
    if cell["feature_id"] and cell["feature_id"] != moving and store.get_entity(cell["feature_id"]):
        raise EditError(f"{store.get_entity(cell['feature_id'])['name']} is already there")
    return cell


def move_place(store: WorldStore, entity_id: str, hex_: list[int]) -> dict[str, Any]:
    e = store.get_entity(entity_id)
    if not e or e["kind"] not in ("settlement", "poi"):
        raise EditError("Only towns and places of interest sit on the map")
    target = _land_free(store, hex_, moving=entity_id)
    old = e["data"].get("hex")
    cells_before = store.get_hexes([tuple(old)] if old else []) + [target]
    after = []
    for h in cells_before:
        if old and [h["col"], h["row"]] == list(old):
            after.append({**h, "feature_id": None})
        else:
            after.append({**h, "feature_id": entity_id})
    before_entities = _snap(store, [entity_id])
    data = {**e["data"], "hex": [target["col"], target["row"]]}
    if target["region_id"] and store.get_entity(target["region_id"]):
        data["region_id"] = target["region_id"]
        data["region"] = store.get_entity(target["region_id"])["name"]
    store.put_entity(e["kind"], e["name"], data, entity_id=entity_id)
    for rid in {e["data"].get("region_id"), data.get("region_id")}:
        if rid and store.get_entity(rid):
            edit.refresh_lore(store, store.get_entity(rid))
    edit.refresh_lore(store, store.get_entity(entity_id))
    return _commit(store, f"Moved {e['name']}", cells_before, after, before_entities)


def add_place(store: WorldStore, kind: str, name: str, hex_: list[int], place_kind: str) -> dict[str, Any]:
    if kind not in ("settlement", "poi"):
        raise EditError("Add a town or a place of interest")
    target = _land_free(store, hex_)
    region_id = target["region_id"] if target["region_id"] and store.get_entity(target["region_id"]) else None
    if not region_id:
        regions = store.list_entities("region")
        if not regions:
            raise EditError("Make a region first")
        region_id = regions[0]["id"]
    entity = edit.create(store, kind, {"name": name, "kind": place_kind, "region_id": region_id}, {"hex": [target["col"], target["row"]]})
    store.put_hexes([{**target, "feature_id": entity["id"]}])
    return {"entity": entity}


def _hexmap(store: WorldStore) -> HexMap:
    cols, rows = _size(store)
    m = HexMap(cols, rows)
    for h in store.load_map()["hexes"]:
        k = (h["col"], h["row"])
        m.terrain[k] = h["terrain"]
        if h["road"]:
            m.road.add(k)
    return m


def add_road(store: WorldStore, from_id: str, to_id: str) -> dict[str, Any]:
    a, b = store.get_entity(from_id), store.get_entity(to_id)
    if not a or not b or not a["data"].get("hex") or not b["data"].get("hex"):
        raise EditError("Pick two places on the map")
    if from_id == to_id:
        raise EditError("Pick two different places")
    path = _route(_hexmap(store), tuple(a["data"]["hex"]), tuple(b["data"]["hex"]))
    if not path:
        raise EditError(f"There's no way over land from {a['name']} to {b['name']}")
    roads_before = store.load_map()["roads"]
    before = store.get_hexes(path)
    after = [{**h, "road": True} for h in before]
    store.set_roads([*roads_before, {"from_id": from_id, "to_id": to_id, "path": [list(p) for p in path]}])
    return _commit(store, f"Road from {a['name']} to {b['name']}", before, after, roads_before=roads_before)


def remove_road(store: WorldStore, index: int) -> dict[str, Any]:
    roads_before = store.load_map()["roads"]
    if not 0 <= index < len(roads_before):
        raise EditError("No such road")
    gone = roads_before[index]
    rest = [r for i, r in enumerate(roads_before) if i != index]
    still = {tuple(p) for r in rest for p in r["path"]}
    before = store.get_hexes([tuple(p) for p in gone["path"] if tuple(p) not in still])
    after = [{**h, "road": False} for h in before]
    store.set_roads(rest)
    names = [store.get_entity(i)["name"] if store.get_entity(i) else "?" for i in (gone["from_id"], gone["to_id"])]
    return _commit(store, f"Removed the road from {names[0]} to {names[1]}", before, after, roads_before=roads_before)
