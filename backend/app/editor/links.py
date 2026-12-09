"""Finds broken links in a world (a person living in a town that's gone) and offers fixes."""

from __future__ import annotations


import difflib
from typing import Any

from app.editor import edit
from app.editor.fields import FIELDS, EditError
from app.storage.world_store import WorldStore
from app.worldgen.hexmap import WATER as hexmap_water
from app.worldgen.hexmap import hex_distance

WATER = set(hexmap_water)


def _guess(store: WorldStore, kind: str, name_hint: str | None, near: list[int] | None = None) -> dict[str, Any] | None:
    """The most likely thing a broken link meant: the same name, else the nearest, else the first."""
    options = [e for e in store.list_entities(kind) if e["data"].get("status") not in ("ruined", "dead")]
    if not options:
        return None
    if name_hint:
        names = {e["name"].lower(): e for e in options}
        hit = difflib.get_close_matches(name_hint.lower(), list(names), n=1, cutoff=0.6)
        if hit:
            return names[hit[0]]
    if near and kind in ("settlement", "poi"):
        placed = [e for e in options if e["data"].get("hex")]
        if placed:
            return min(placed, key=lambda e: hex_distance(tuple(e["data"]["hex"]), tuple(near)))
    return options[0]


def check(store: WorldStore) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    entities = {e["id"]: e for e in store.list_entities()}

    def add(eid: str, field: str, message: str, fixes: list[dict[str, Any]]) -> None:
        e = entities.get(eid)
        issues.append(
            {
                "id": f"{eid}|{field}",
                "entity_id": eid,
                "entity_name": e["name"] if e else eid,
                "kind": e["kind"] if e else "",
                "field": field,
                "message": message,
                "fixes": fixes,
            }
        )

    for e in entities.values():
        for f in FIELDS.get(e["kind"], []):
            v = e["data"].get(f["key"])
            if f["type"] == "ref" and v:
                target = entities.get(v)
                if target and target["kind"] == f["ref"]:
                    continue
                hint = e["data"].get(f.get("name_key") or "") if f.get("name_key") else None
                guess = _guess(store, f["ref"], hint if isinstance(hint, str) else None, e["data"].get("hex"))
                fixes = []
                if guess:
                    fixes.append({"label": f"Link to {guess['name']}", "set": {f["key"]: guess["id"]}})
                if not f.get("required"):
                    fixes.append({"label": "Clear the link", "set": {f["key"]: None}})
                add(e["id"], f["key"], f"{f['label']} points at something that no longer exists.", fixes)
            elif f["type"] == "ref" and f.get("required") and not v:
                guess = _guess(store, f["ref"], None, e["data"].get("hex"))
                add(e["id"], f["key"], f"{f['label']} is missing.",
                    [{"label": f"Link to {guess['name']}", "set": {f["key"]: guess["id"]}}] if guess else [])
            elif f["type"] == "refs" and v:
                keep = [x for x in v if x in entities and entities[x]["kind"] == f["ref"]]
                if len(keep) != len(v):
                    add(e["id"], f["key"], f"{f['label']} lists {len(v) - len(keep)} that no longer exist.",
                        [{"label": "Drop the missing ones", "set": {f["key"]: keep}}])
        if e["kind"] in ("settlement", "poi"):
            h = e["data"].get("hex")
            cell = store.get_hexes([tuple(h)])[0] if h and store.get_hexes([tuple(h)]) else None
            if not cell:
                add(e["id"], "hex", "It isn't on the map.", [{"label": "Put it on the nearest free land", "place": True}])
            elif cell["terrain"] in WATER or cell["feature_id"] not in (None, e["id"]):
                why = "It sits in the water." if cell["terrain"] in WATER else "Another place sits on the same spot."
                add(e["id"], "hex", why, [{"label": "Move it to the nearest free land", "place": True}])
        if e["kind"] == "npc" and e["data"].get("settlement_id"):
            town = entities.get(e["data"]["settlement_id"])
            if town and town["data"].get("status") == "ruined" and e["data"].get("status") != "dead":
                guess = _guess(store, "settlement", None, town["data"].get("hex"))
                fixes = [{"label": "Mark them dead", "set": {"status": "dead"}}]
                if guess:
                    fixes.insert(0, {"label": f"Move them to {guess['name']}", "set": {"settlement_id": guess["id"]}})
                add(e["id"], "settlement_id", f"Lives in {town['name']}, which lies in ruins.", fixes)

    # Codex entries about things that are gone.
    for entry in store.list_lore(include_undiscovered=True):
        eid = entry.get("entity_id")
        if eid and eid not in entities:
            issues.append({
                "id": f"{entry['id']}|lore", "entity_id": entry["id"], "entity_name": entry["title"], "kind": "lore",
                "field": "entity_id", "message": "This codex entry is about something that no longer exists.",
                "fixes": [{"label": "Delete the entry", "delete_lore": True}, {"label": "Keep it as plain lore", "unlink_lore": True}],
            })  # fmt: skip

    # Where the story starts, and where the player is.
    opening = store.get_meta("opening") or {}
    start = opening.get("starting_settlement_id")
    if start and start not in entities:
        guess = _guess(store, "settlement", None)
        issues.append({
            "id": "opening|start", "entity_id": "opening", "entity_name": "The opening scene", "kind": "world",
            "field": "starting_settlement_id", "message": "The story starts in a town that no longer exists.",
            "fixes": [{"label": f"Start in {guess['name']}", "start": guess["id"]}] if guess else [],
        })  # fmt: skip
    for c in store.list_characters():
        loc = (c.get("location") or {}).get("settlement_id")
        if loc and loc not in entities:
            issues.append({
                "id": f"{c['id']}|location", "entity_id": c["id"], "entity_name": c["name"], "kind": "character",
                "field": "location", "message": "Is in a town that no longer exists.",
                "fixes": [{"label": "Leave them in the open country", "clear_location": True}],
            })  # fmt: skip
    return issues


def _free_land_near(store: WorldStore, near: list[int] | None) -> list[int]:
    cells = [h for h in store.load_map()["hexes"] if h["terrain"] not in WATER and not h["feature_id"]]
    if not cells:
        raise EditError("There's no free land left on the map")
    if not near:
        near = [cells[len(cells) // 2]["col"], cells[len(cells) // 2]["row"]]
    best = min(cells, key=lambda h: hex_distance((h["col"], h["row"]), tuple(near)))
    return [best["col"], best["row"]]


def fix(store: WorldStore, issue_id: str, choice: int) -> list[dict[str, Any]]:
    issue = next((i for i in check(store) if i["id"] == issue_id), None)
    if not issue:
        raise EditError("That problem is already gone")
    if not 0 <= choice < len(issue["fixes"]):
        raise EditError("Pick one of the offered fixes")
    f = issue["fixes"][choice]
    eid = issue["entity_id"]
    if "set" in f:
        e = store.get_entity(eid)
        # Write the link straight in (the form would reject the broken value it replaces).
        before = {"id": e["id"], "kind": e["kind"], "name": e["name"], "data": e["data"]}
        data = {**e["data"]}
        for k, v in f["set"].items():
            if v is None and k == "status":
                data.pop(k, None)
            else:
                data[k] = v
        from app.editor.fields import sync_names

        data = sync_names(store, data, e["kind"])
        store.put_entity(e["kind"], e["name"], data, entity_id=eid)
        store.log_edit("update", eid, f"Fixed a link: {issue['entity_name']}", before,
                       {**before, "data": data})  # fmt: skip
        edit.refresh_lore(store, store.get_entity(eid))
    elif f.get("place"):
        from app.editor.mapedit import move_place

        e = store.get_entity(eid)
        move_place(store, eid, _free_land_near(store, e["data"].get("hex")))
    elif f.get("delete_lore"):
        store.delete_lore(eid)
    elif f.get("unlink_lore"):
        entry = store.get_lore(eid)
        store.put_lore_row({**entry, "entity_id": None})
    elif f.get("start"):
        opening = store.get_meta("opening") or {}
        opening["starting_settlement_id"] = f["start"]
        store.set_meta("opening", opening)
    elif f.get("clear_location"):
        c = store.get_character(eid)
        data = {k: v for k, v in c.items() if k not in ("id", "owner", "name", "created_at", "updated_at")}
        data["location"] = {**(c.get("location") or {}), "settlement_id": None}
        store.put_character(c["name"], data, owner=c["owner"], character_id=eid)
    return check(store)
