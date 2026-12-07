"""What the editor lets you change for each kind of thing, and how a form becomes data.

Fields are typed so an edit can't break the game's numbers: choices come from the same
enums the world builder uses, links point at things that exist, and numbers are clamped.
Derived numbers (a people's ability bonuses and speed, a class's hit die and saves) are
recomputed from the templates after an edit, as at world creation.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from app.domain import Ability, Alignment
from app.rules.templates import apply_class_template, apply_race_template
from app.storage.world_store import WorldStore
from app.worldgen import schemas as sc


class EditError(ValueError):
    pass


def _opts(enum: type[Enum]) -> list[str]:
    return [e.value for e in enum]


ALIGN = _opts(Alignment)
ABIL = _opts(Ability)


def F(key: str, label: str, type_: str = "text", **kw: Any) -> dict[str, Any]:  # noqa: N802
    return {"key": key, "label": label, "type": type_, **kw}


NAME = F("name", "Name", max=80, required=True)
TRAITS = {"name": ("text", 80), "description": ("long", 400)}

FIELDS: dict[str, list[dict[str, Any]]] = {
    "region": [
        NAME,
        F("biome", "Land", "select", options=_opts(sc.Biome)),
        F("location", "Where on the map", "select", options=_opts(sc.Compass)),
        F("description", "Description", "long", max=1500),
        F("danger_level", "Danger (1 safe, 5 deadly)", "int", min=1, max=5),
        F("foes", "Who attacks travellers", "objects", max_items=6, item=[
            F("name", "Foe", max=80), F("threat", "Threat", "select", options=_opts(sc.FoeThreat)),
            F("attack_name", "Attack", max=80), F("ranged", "Ranged", "bool"),
            F("description", "Description", "long", max=200),
        ]),
    ],
    "settlement": [
        NAME,
        F("kind", "Kind", "select", options=_opts(sc.SettlementKind)),
        F("region_id", "Region", "ref", ref="region", name_key="region", required=True),
        F("ruling_faction_id", "Ruled by", "ref", ref="faction", name_key="ruling_faction"),
        F("description", "Description", "long", max=1500),
        F("notable_places", "Notable places", "list", max_items=6, max=120),
        F("race_ids", "Peoples", "refs", ref="race", name_key="main_races"),
    ],
    "poi": [
        NAME,
        F("kind", "Kind", "select", options=_opts(sc.PoiKind)),
        F("region_id", "Region", "ref", ref="region", name_key="region", required=True),
        F("description", "Description", "long", max=1500),
        F("danger_level", "Danger (1 safe, 5 deadly)", "int", min=1, max=5),
        F("rumor", "What locals whisper", "long", max=300),
    ],
    "faction": [
        NAME,
        F("kind", "Kind", "select", options=_opts(sc.FactionKind)),
        F("description", "Description", "long", max=1500),
        F("goals", "Goals", "list", max_items=3, max=120),
        F("alignment", "Alignment", "select", options=ALIGN),
        F("home_region_id", "Seat", "ref", ref="region", name_key="home_region"),
        F("leader_name", "Leader", max=80),
        F("leader_title", "Leader's title", max=80),
        F("leader_id", "Leader in the world", "ref", ref="npc"),
        F("attitude_to_outsiders", "Attitude to outsiders", "select", options=_opts(sc.Attitude)),
        F("rival_ids", "Rivals", "refs", ref="faction", name_key="rivals"),
    ],
    "npc": [
        NAME,
        F("race_id", "People", "ref", ref="race", name_key="race", required=True),
        F("occupation", "Occupation", max=120),
        F("settlement_id", "Lives in", "ref", ref="settlement", name_key="settlement"),
        F("faction_id", "Faction", "ref", ref="faction", name_key="faction"),
        F("alignment", "Alignment", "select", options=ALIGN),
        F("personality", "Personality", "long", max=400),
        F("appearance", "Appearance", "long", max=300),
        F("wants", "Wants", "long", max=300),
        F("secret", "Secret (the DM only)", "long", max=300),
        F("status", "Alive or dead", "select", options=["alive", "dead"]),
    ],
    "race": [
        NAME,
        F("description", "Description", "long", max=1500),
        F("appearance", "Appearance", "long", max=500),
        F("culture", "Culture", "long", max=600),
        F("homeland", "Homeland", max=120),
        F("size", "Size", "select", options=_opts(sc.Size)),
        F("lifespan_years", "Lifespan (years)", "int", min=20, max=2000),
        F("best_ability", "Most gifted in (+2)", "select", options=ABIL),
        F("second_ability", "Also good at (+1)", "select", options=ABIL),
        F("traits", "Traits", "objects", max_items=3, item=[F("name", "Trait", max=80), F("description", "What it does", "long", max=400)]),
        F("typical_alignment", "Typical alignment", "select", options=ALIGN),
        F("playable", "Players can choose it", "bool"),
    ],
    "class": [
        NAME,
        F("description", "Description", "long", max=1500),
        F("role", "Role (sets hit die, armor and saves)", "select", options=_opts(sc.ClassRole)),
        F("key_ability", "Key ability", "select", options=ABIL),
        F("uses_magic", "Uses magic", "bool"),
        F("magic_source", "Power source", max=120),
        F("resource_name", "Technique pool name (Grit, Ki, Fury...)", max=40),
        F("features", "Features", "objects", max_items=4, item=[F("name", "Feature", max=80), F("description", "What it does", "long", max=400)]),
    ],
    "subclass": [
        NAME,
        F("class_id", "Class", "ref", ref="class", name_key="class", required=True),
        F("description", "Description", "long", max=1500),
        F("features", "Features", "objects", max_items=3, item=[F("name", "Feature", max=80), F("description", "What it does", "long", max=400)]),
    ],
    "deity": [
        NAME,
        F("domain", "Domain", max=120),
        F("alignment", "Alignment", "select", options=ALIGN),
        F("description", "Description", "long", max=1500),
    ],
}
KINDS = list(FIELDS)

# Blank data for something made in the editor.
DEFAULTS: dict[str, dict[str, Any]] = {
    "region": {"biome": "plains", "location": "center", "description": "", "danger_level": 2, "foes": []},
    "settlement": {"kind": "village", "description": "", "notable_places": [], "race_ids": [], "ruling_faction_id": None},
    "poi": {"kind": "ruin", "description": "", "danger_level": 2, "rumor": ""},
    "faction": {"kind": "other", "description": "", "goals": [], "alignment": "true neutral", "home_region_id": None,
                "leader_name": "", "leader_title": "", "attitude_to_outsiders": "neutral", "rival_ids": []},
    "npc": {"occupation": "", "settlement_id": None, "faction_id": None, "alignment": "true neutral",
            "personality": "", "appearance": "", "wants": "", "secret": ""},
    "race": {"description": "", "appearance": "", "culture": "", "homeland": "", "size": "medium", "lifespan_years": 80,
             "best_ability": "CON", "second_ability": "WIS", "traits": [], "typical_alignment": "true neutral",
             "playable": True},
    "class": {"description": "", "role": "hybrid", "key_ability": "STR", "uses_magic": False, "magic_source": "", "resource_name": "", "features": []},
    "subclass": {"class_id": None, "description": "", "features": []},
    "deity": {"domain": "", "alignment": "true neutral", "description": ""},
}  # fmt: skip


def schema() -> dict[str, Any]:
    return {"kinds": KINDS, "fields": FIELDS}


def _text(v: Any, limit: int) -> str:
    return ("" if v is None else str(v)).strip()[:limit]


def _value(store: WorldStore, f: dict[str, Any], v: Any) -> Any:
    t = f["type"]
    if t == "text":
        out = _text(v, f.get("max", 200))
        if f.get("required") and not out:
            raise EditError(f"{f['label']} can't be empty")
        return out
    if t == "long":
        return _text(v, f.get("max", 1500))
    if t == "int":
        try:
            n = int(v)
        except (TypeError, ValueError) as exc:
            raise EditError(f"{f['label']} must be a number") from exc
        return max(f.get("min", -(10**9)), min(f.get("max", 10**9), n))
    if t == "bool":
        return bool(v)
    if t == "select":
        if v not in f["options"]:
            raise EditError(f"{f['label']}: pick one of {', '.join(f['options'])}")
        return v
    if t == "list":
        items = [_text(x, f.get("max", 120)) for x in (v or [])]
        return [x for x in items if x][: f.get("max_items", 10)]
    if t == "objects":
        out = []
        for raw in (v or [])[: f.get("max_items", 6)]:
            if not isinstance(raw, dict):
                continue
            item = {sub["key"]: _value(store, sub, raw.get(sub["key"], False if sub["type"] == "bool" else "")) for sub in f["item"]}
            if any(isinstance(x, str) and x for x in item.values()):
                out.append(item)
        return out
    if t == "ref":
        if not v:
            if f.get("required"):
                raise EditError(f"{f['label']}: pick one")
            return None
        e = store.get_entity(str(v))
        if not e or e["kind"] != f["ref"]:
            raise EditError(f"{f['label']}: there's no {f['ref']} with id {v}")
        return e["id"]
    if t == "refs":
        out = []
        for x in v or []:
            e = store.get_entity(str(x))
            if not e or e["kind"] != f["ref"]:
                raise EditError(f"{f['label']}: there's no {f['ref']} with id {x}")
            if e["id"] not in out:
                out.append(e["id"])
        return out
    raise EditError(f"Unknown field type {t}")


def sync_names(store: WorldStore, data: dict[str, Any], kind: str) -> dict[str, Any]:
    """Keep the plain-name copies of links (e.g. ``ruling_faction``) in step with the ids."""
    for f in FIELDS.get(kind, []):
        key = f.get("name_key")
        if not key:
            continue
        v = data.get(f["key"])
        if f["type"] == "ref":
            e = store.get_entity(v) if v else None
            data[key] = e["name"] if e else ""
        elif f["type"] == "refs":
            data[key] = [e["name"] for x in v or [] if (e := store.get_entity(x))]
    return data


def derive(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Recompute the numbers that come from templates."""
    if kind == "race":
        data = {k: v for k, v in data.items() if k not in ("ability_bonuses", "speed")}
        return apply_race_template(data)
    if kind == "class":
        data = {k: v for k, v in data.items() if k not in ("hit_die", "saving_throws")}
        return apply_class_template(data)
    return data


def clean(store: WorldStore, kind: str, form: dict[str, Any], current: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Validate a form for ``kind`` and merge it over the current data. Returns (name, data)."""
    if kind not in FIELDS:
        raise EditError(f"Things of kind {kind} can't be edited here")
    data = dict(current or DEFAULTS.get(kind, {}))
    name = None
    for f in FIELDS[kind]:
        if f["key"] not in form:
            if f["key"] == "name" and current is None:
                raise EditError("Name can't be empty")
            continue
        v = _value(store, f, form[f["key"]])
        if f["key"] == "name":
            name = v
        if f["key"] == "status" and v == "alive":
            data.pop("status", None)
            continue
        data[f["key"]] = v
    data["name"] = name or data.get("name", "")
    return data["name"], derive(kind, sync_names(store, data, kind))
