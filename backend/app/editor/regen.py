"""Regenerate one piece of the world with the world-building model, as a draft.

The draft fills the editor's form; nothing is saved until the player presses Save, so a
bad draft costs nothing. Links come back as names and are matched to the world's things;
if a name doesn't match, the current link is kept.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from app.editor.fields import FIELDS, EditError
from app.llm.structured import LLMService
from app.storage.world_store import WorldStore
from app.worldgen import prompts
from app.worldgen import schemas as sc
from app.worldgen.pipeline import NameMatcher
from app.worldgen.settings import WorldSettings

SCHEMAS: dict[str, type[BaseModel]] = {
    "region": sc.Region,
    "settlement": sc.Settlement,
    "poi": sc.PointOfInterest,
    "faction": sc.Faction,
    "npc": sc.NPC,
    "race": sc.Race,
    "class": sc.CharClass,
    "deity": sc.Deity,
}
NOUN = {"poi": "place of interest", "npc": "person", "race": "people", "class": "class", "settlement": "settlement"}


def _matcher(store: WorldStore, kind: str) -> NameMatcher:
    return NameMatcher({e["name"]: e["id"] for e in store.list_entities(kind)})


def _context(store: WorldStore) -> str:
    ov = store.get_meta("overview") or {}
    lines = [f"WORLD: {ov.get('name', '')}. {ov.get('tagline', '')}", (ov.get("premise") or "")[:700]]
    for kind, label in (("region", "Regions"), ("faction", "Factions"), ("race", "Peoples"), ("settlement", "Settlements")):
        names = [e["name"] for e in store.list_entities(kind)]
        if names:
            lines.append(f"{label}: {', '.join(names[:20])}")
    return "\n".join(lines)


def _current(entity: dict[str, Any]) -> dict[str, Any]:
    """The entity as the model knows the shape: names instead of ids, no game numbers."""
    model = SCHEMAS[entity["kind"]]
    d = entity["data"]
    return {k: d.get(k) for k in model.model_fields if k in d} | {"name": entity["name"]}


def _to_form(store: WorldStore, entity: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    form: dict[str, Any] = {}
    data = entity["data"]
    for f in FIELDS[entity["kind"]]:
        key = f["key"]
        if f["type"] == "ref":
            hint = out.get(f.get("name_key") or "")
            hit = _matcher(store, f["ref"]).match(hint) if isinstance(hint, str) and hint.strip() else None
            form[key] = hit or data.get(key)
        elif f["type"] == "refs":
            hints = out.get(f.get("name_key") or "") or []
            m = _matcher(store, f["ref"])
            hits = [h for n in hints if (h := m.match(n)) and h != entity["id"]]
            form[key] = hits or data.get(key) or []
        elif key in out:
            form[key] = out[key]
        else:
            form[key] = data.get(key)
    form["name"] = out.get("name") or entity["name"]
    if entity["kind"] == "npc":
        form["status"] = data.get("status", "alive")
    return form


async def draft(llm: LLMService, store: WorldStore, entity_id: str, guidance: str = "") -> dict[str, Any]:
    entity = store.get_entity(entity_id)
    if not entity or entity["kind"] not in SCHEMAS:
        raise EditError("That can't be regenerated")
    kind = entity["kind"]
    settings = WorldSettings.model_validate(store.get_meta("settings") or {"prompt": "a world"})
    ask = guidance.strip()[:600] or "Make it more vivid and specific, and keep its place in the world."
    task = (
        f"Rewrite this {NOUN.get(kind, kind)} for the world above. {ask}\n"
        "Keep the same name unless asked for a new one. Refer to regions, factions, peoples and settlements "
        "by the names listed above.\n\n"
        f"CURRENT VERSION:\n{json.dumps(_current(entity), ensure_ascii=False)}"
    )
    messages = [
        {"role": "system", "content": prompts.system_prompt(settings)},
        {"role": "user", "content": f"ESTABLISHED SO FAR:\n{_context(store)}\n\nTASK:\n{task}"},
    ]
    result = await llm.generate_json("worldgen", SCHEMAS[kind], messages)
    out = result.model_dump(mode="json")
    return {"entity_id": entity_id, "kind": kind, "form": _to_form(store, entity, out)}
