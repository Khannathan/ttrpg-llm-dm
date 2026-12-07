"""Saving, creating, deleting and undoing edits to the world's things.

Each change is logged with what it replaced. The matching codex entry is re-written from
the new data (keeping its "Recent events" and its own revision history), unless the player
wrote or rewrote that entry themselves.
"""

from __future__ import annotations

from typing import Any

from app.editor.fields import FIELDS, EditError, clean
from app.storage.world_store import WorldStore
from app.worldgen.codex import render

RECENT = "\n\n## Recent events\n"


def _lore_for(store: WorldStore, entity_id: str) -> list[dict[str, Any]]:
    return [e for e in store.list_lore(include_undiscovered=True) if e.get("entity_id") == entity_id]


def _snapshot(store: WorldStore, entity_id: str) -> dict[str, Any] | None:
    e = store.get_entity(entity_id)
    if not e:
        return None
    return {"id": e["id"], "kind": e["kind"], "name": e["name"], "data": e["data"]}


def refresh_lore(store: WorldStore, entity: dict[str, Any]) -> None:
    """Re-write the codex entry for ``entity`` (or add one if it has none)."""
    out = render(store, entity)
    if not out:
        return
    title, category, body = out
    entries = _lore_for(store, entity["id"])
    if not entries:
        store.add_lore(title, category, body, entity_id=entity["id"], discovered=True, source="generated")
        return
    for entry in entries:
        if entry["source"] in ("player", "expanded"):
            if entry["title"] != title:  # the player's words stay; only the name follows
                store.update_lore(entry["id"], title=title)
            continue
        _, sep, tail = entry["body"].partition(RECENT)
        store.update_lore(entry["id"], title=title, body=body + (RECENT + tail if sep else ""))


def _dependents(store: WorldStore, entity_id: str) -> list[dict[str, Any]]:
    """Things that link to ``entity_id`` (their codex entries name it)."""
    out = []
    for kind, fields in FIELDS.items():
        keys = [f["key"] for f in fields if f["type"] in ("ref", "refs")]
        for e in store.list_entities(kind):
            for k in keys:
                v = e["data"].get(k)
                if v == entity_id or (isinstance(v, list) and entity_id in v):
                    out.append(e)
                    break
    return out


def _after_change(store: WorldStore, entity: dict[str, Any], renamed: bool) -> None:
    refresh_lore(store, entity)
    if renamed:  # copies of the old name live in things that link here
        from app.editor.fields import sync_names

        for dep in _dependents(store, entity["id"]):
            data = sync_names(store, dict(dep["data"]), dep["kind"])
            store.put_entity(dep["kind"], dep["name"], data, entity_id=dep["id"])
            refresh_lore(store, store.get_entity(dep["id"]))
    if entity["kind"] == "class":  # an undo may have put back older abilities or another role
        from app.characters.book import sync_characters

        sync_characters(store, entity["id"])
    if entity["kind"] == "settlement" and entity["data"].get("region_id"):
        region = store.get_entity(entity["data"]["region_id"])
        if region:
            refresh_lore(store, region)


def update(store: WorldStore, entity_id: str, form: dict[str, Any], label: str = "") -> dict[str, Any]:
    before = _snapshot(store, entity_id)
    if not before:
        raise EditError("That no longer exists")
    name, data = clean(store, before["kind"], form, before["data"])
    if name == before["name"] and data == before["data"]:
        return store.get_entity(entity_id)
    store.put_entity(before["kind"], name, data, entity_id=entity_id)
    after = _snapshot(store, entity_id)
    store.log_edit("update", entity_id, label or f"Edited {name}", before, after)
    _after_change(store, store.get_entity(entity_id), renamed=name != before["name"])
    if before["kind"] == "settlement" and before["data"].get("region_id") != data.get("region_id"):
        old = store.get_entity(before["data"].get("region_id") or "")
        if old:
            refresh_lore(store, old)
    return store.get_entity(entity_id)


def create(store: WorldStore, kind: str, form: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    name, data = clean(store, kind, form)
    data.update(extra or {})
    entity_id = store.put_entity(kind, name, data)
    store.log_edit("create", entity_id, f"Added {name}", None, _snapshot(store, entity_id))
    _after_change(store, store.get_entity(entity_id), renamed=False)
    return store.get_entity(entity_id)


def delete(store: WorldStore, entity_id: str) -> None:
    before = _snapshot(store, entity_id)
    if not before:
        raise EditError("That no longer exists")
    lore = _lore_for(store, entity_id)
    hexes = [h for h in store.load_map()["hexes"] if h["feature_id"] == entity_id]
    store.delete_entity(entity_id)
    for entry in lore:
        store.delete_lore(entry["id"])
    if hexes:
        store.put_hexes([{**h, "feature_id": None} for h in hexes])
    store.log_edit("delete", entity_id, f"Removed {before['name']}", {**before, "lore": lore, "hexes": hexes}, None)


def restore(store: WorldStore, edit_id: int) -> dict[str, Any]:
    """Undo one edit: put back what it replaced. The undo is itself an edit, so it can be undone too."""
    edit = store.get_edit(edit_id)
    if not edit:
        raise EditError("No such edit")
    action, before = edit["action"], edit["before"]
    if action == "map":
        from app.editor.mapedit import write_cells

        return write_cells(store, before, f"Undid: {edit['label']}")
    if action == "settings":
        current = store.get_meta("settings") or {}
        restored = {**current, **before}
        store.set_meta("settings", {k: v for k, v in restored.items() if v is not None})
        store.log_edit("settings", "settings", f"Undid: {edit['label']}", {k: current.get(k) for k in before}, before)
        return {"settings": store.get_meta("settings")}
    if action == "create":
        if store.get_entity(edit["target"]):
            delete(store, edit["target"])
        return {"removed": edit["target"]}
    if action == "delete":
        if store.get_entity(before["id"]):
            raise EditError(f"{before['name']} is already back")
        store.put_entity(before["kind"], before["name"], before["data"], entity_id=before["id"])
        for entry in before.get("lore", []):
            store.put_lore_row(entry)
        if before.get("hexes"):
            store.put_hexes(before["hexes"])
        store.log_edit("create", before["id"], f"Brought back {before['name']}", None, _snapshot(store, before["id"]))
        return {"entity": store.get_entity(before["id"])}
    # update: put the old version back
    current = _snapshot(store, before["id"])
    if not current:
        raise EditError(f"{before['name']} has been removed; undo the removal first")
    store.put_entity(before["kind"], before["name"], before["data"], entity_id=before["id"])
    store.log_edit("update", before["id"], f"Undid: {edit['label']}", current, _snapshot(store, before["id"]))
    _after_change(store, store.get_entity(before["id"]), renamed=current["name"] != before["name"])
    return {"entity": store.get_entity(before["id"])}
