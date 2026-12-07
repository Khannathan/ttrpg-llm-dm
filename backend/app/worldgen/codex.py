"""Turns generated entities into lore codex entries (markdown).

Secrets stay out of the codex: an NPC's ``secret`` lives only in the entity data for the
DM. ``discovered`` marks what the player already knows: common knowledge (the world,
peoples, classes, gods, factions, regions, settlements) plus the people and places near
the starting town. Later stages reveal the rest as the player explores.
"""

from __future__ import annotations

from typing import Any

from app.rules import abilities as abl
from app.storage.world_store import WorldStore


def _names(store: WorldStore) -> dict[str, str]:
    return {e["id"]: e["name"] for e in store.list_entities()}


def _list(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items if i)


CATEGORY = {
    "deity": "deity", "race": "race", "class": "class", "subclass": "class", "region": "region", "faction": "faction",
    "settlement": "settlement", "poi": "location", "npc": "npc",
}  # fmt: skip


def render(store: WorldStore, e: dict[str, Any], names: dict[str, str] | None = None) -> tuple[str, str, str] | None:
    """The codex entry for one entity: (title, category, markdown body). Used at creation and by the editor."""
    names = _names(store) if names is None else names

    def name(entity_id: str | None) -> str:
        return names.get(entity_id or "", "")

    d = e["data"]
    kind = e["kind"]
    if kind == "deity":
        body = f"**Domain:** {d.get('domain', '')}  \n**Alignment:** {d.get('alignment', '')}\n\n{d.get('description', '')}"
    elif kind == "race":
        bonuses = ", ".join(f"{b['ability']} {b['bonus']:+d}" for b in d.get("ability_bonuses", []))
        traits = _list([f"**{t['name']}.** {t['description']}" for t in d.get("traits", [])])
        playable = "" if d.get("playable", True) else "  \n*Not a playable people.*"
        body = (
            f"{d.get('description', '')}\n\n**Appearance.** {d.get('appearance', '')}\n\n**Culture.** {d.get('culture', '')}\n\n"
            f"**Homeland:** {d.get('homeland', '')}  \n**Size:** {d.get('size', '')} · **Speed:** {d.get('speed', 30)} ft · "
            f"**Lifespan:** about {d.get('lifespan_years', '?')} years  \n**Ability bonuses:** {bonuses}  \n"
            f"**Typical alignment:** {d.get('typical_alignment', '')}"
            f"{playable}\n\n**Traits**\n{traits}"
        )
    elif kind == "class":
        feats = _list([f"**{t['name']}.** {t['description']}" for t in d.get("features", [])])
        magic = f"  \n**Power source:** {d['magic_source']}" if d.get("uses_magic") and d.get("magic_source") else ""
        if d.get("role", "martial") in abl.POOL_ROLES:
            pool = d.get("resource_name") or abl.POOL_NAMES[d.get("role", "martial")]
            magic += f"  \n**Techniques draw on:** {pool} (refilled by a short or long rest)"
        body = (
            f"{d.get('description', '')}\n\n**Role:** {d.get('role', '')} · **Hit die:** d{d.get('hit_die', 8)} · "
            f"**Armor:** {d.get('armor_training', '')}  \n**Primary:** {', '.join(d.get('primary_abilities', []))} · "
            f"**Saves:** {', '.join(d.get('saving_throws', []))}{magic}\n\n**Features**\n{feats}"
        )
    elif kind == "subclass":
        feats = _list([f"**{t['name']}.** {t['description']}" for t in d.get("features", [])])
        powers = _list([f"**{a['name']}** (level {a['level']}). {a.get('description', '')}" for a in d.get("abilities", [])])
        body = (
            f"*A path of the {name(d.get('class_id')) or d.get('class', '')}, chosen at level 3.*\n\n"
            f"{d.get('description', '')}\n\n**Features**\n{feats}"
            + (f"\n\n**Abilities**\n{powers}" if powers else "")
        )
    elif kind == "region":
        towns = [t["name"] for t in store.list_entities("settlement") if t["data"].get("region_id") == e["id"]]
        body = (
            f"{d.get('description', '')}\n\n**Land:** {d.get('biome', '')} in the {d.get('location', '')} · "
            f"**Danger:** {d.get('danger_level', 2)}/5"
            + (f"\n\n**Settlements**\n{_list(towns)}" if towns else "")
        )
    elif kind == "faction":
        rivals = ", ".join(name(r) for r in d.get("rival_ids", [])) or "none known"
        body = (
            f"{d.get('description', '')}\n\n**Kind:** {str(d.get('kind', '')).replace('_', ' ')} · **Alignment:** {d.get('alignment', '')}  \n"
            f"**Seat:** {name(d.get('home_region_id'))} · **Led by:** {d.get('leader_name', '')}, {d.get('leader_title', '')}  \n"
            f"**Attitude to outsiders:** {d.get('attitude_to_outsiders', '')} · **Rivals:** {rivals}\n\n"
            f"**Known goals**\n{_list(d.get('goals', []))}"
        )
    elif kind == "settlement":
        ruler = name(d.get("ruling_faction_id")) or "independent"
        peoples = ", ".join(name(r) for r in d.get("race_ids", []))
        body = (
            f"{d.get('description', '')}\n\n**{str(d.get('kind', 'town')).title()}** in {name(d.get('region_id'))} · "
            f"**Ruled by:** {ruler}  \n**Peoples:** {peoples}\n\n**Notable places**\n{_list(d.get('notable_places', []))}"
        )
        if d.get("status") == "ruined":
            body = "*In ruins.*\n\n" + body
    elif kind == "poi":
        body = (
            f"{d.get('description', '')}\n\n**{str(d.get('kind', 'ruin')).title()}** in {name(d.get('region_id'))} · "
            f"**Danger:** {d.get('danger_level', 2)}/5\n\n**Rumor:** {d.get('rumor', '')}"
        )
    elif kind == "npc":
        bits: list[Any] = [
            f"**{d.get('occupation', '')}** in {name(d.get('settlement_id'))} · {name(d.get('race_id'))} · {d.get('alignment', '')}",
        ]
        if d.get("faction_id"):
            bits.append(f"**Faction:** {name(d['faction_id'])}")
        if d.get("appearance"):
            bits.append(d["appearance"])
        if d.get("personality"):
            bits.append(f"**Manner.** {d['personality']}")
        if d.get("status") == "dead":
            bits.insert(0, "*Dead.*")
        body = "\n\n".join(bits)
    else:
        return None
    return e["name"], CATEGORY[kind], body


def build_codex(store: WorldStore) -> None:
    store.clear_lore("generated")
    names = _names(store)
    ov = store.get_meta("overview")
    opening = store.get_meta("opening")
    start_id = opening["starting_settlement_id"]
    start_region = store.get_entity(start_id)["data"]["region_id"]

    # World and history
    store.add_lore(
        ov["name"],
        "world",
        f"*{ov['tagline']}*\n\n{ov['premise']}\n\n**Themes:** {', '.join(ov['themes'])}\n\n"
        f"**Reckoning of years:** {ov['calendar_note']}",
    )
    for i, era in enumerate(ov["history"], 1):
        store.add_lore(era["name"], "history", era["summary"], tags=[f"era-{i}"])
    for legend in opening.get("legends", []):
        store.add_lore(legend["title"], "legend", legend["text"])

    for kind in ("deity", "race", "class", "region", "faction", "settlement", "poi", "npc"):
        for e in store.list_entities(kind):
            title, category, body = render(store, e, names)
            discovered = True
            if kind == "poi":
                discovered = e["data"]["region_id"] == start_region
            elif kind == "npc":
                discovered = e["data"]["settlement_id"] == start_id
            store.add_lore(title, category, body, entity_id=e["id"], discovered=discovered)

    for hook in opening.get("hooks", []):
        store.add_lore(hook["title"], "rumor", hook["summary"], tags=["hook"])
