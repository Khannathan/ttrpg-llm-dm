"""Turns generated entities into lore codex entries (markdown).

Secrets stay out of the codex: an NPC's ``secret`` lives only in the entity data for the
DM. ``discovered`` marks what the player already knows: common knowledge (the world,
peoples, classes, gods, factions, regions, settlements) plus the people and places near
the starting town. Later stages reveal the rest as the player explores.
"""

from __future__ import annotations

from typing import Any

from app.storage.world_store import WorldStore


def _names(store: WorldStore) -> dict[str, str]:
    return {e["id"]: e["name"] for e in store.list_entities()}


def _list(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items if i)


def build_codex(store: WorldStore) -> None:
    store.clear_lore("generated")
    names = _names(store)
    ov = store.get_meta("overview")
    opening = store.get_meta("opening")
    start_id = opening["starting_settlement_id"]
    start_region = store.get_entity(start_id)["data"]["region_id"]

    def name(entity_id: str | None) -> str:
        return names.get(entity_id or "", "")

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

    for e in store.list_entities("deity"):
        d = e["data"]
        store.add_lore(
            e["name"], "deity", f"**Domain:** {d['domain']}  \n**Alignment:** {d['alignment']}\n\n{d['description']}",
            entity_id=e["id"],
        )

    for e in store.list_entities("race"):
        d = e["data"]
        bonuses = ", ".join(f"{b['ability']} {b['bonus']:+d}" for b in d["ability_bonuses"])
        traits = _list([f"**{t['name']}.** {t['description']}" for t in d["traits"]])
        playable = "" if d["playable"] else "  \n*Not a playable people.*"
        store.add_lore(
            e["name"],
            "race",
            f"{d['description']}\n\n**Appearance.** {d['appearance']}\n\n**Culture.** {d['culture']}\n\n"
            f"**Homeland:** {d['homeland']}  \n**Size:** {d['size']} · **Speed:** {d['speed']} ft · "
            f"**Lifespan:** about {d['lifespan_years']} years  \n**Ability bonuses:** {bonuses}  \n"
            f"**Typical alignment:** {d['typical_alignment']}"
            f"{playable}\n\n**Traits**\n{traits}",
            entity_id=e["id"],
        )

    for e in store.list_entities("class"):
        d = e["data"]
        feats = _list([f"**{t['name']}.** {t['description']}" for t in d["features"]])
        magic = f"  \n**Power source:** {d['magic_source']}" if d["uses_magic"] and d["magic_source"] else ""
        store.add_lore(
            e["name"],
            "class",
            f"{d['description']}\n\n**Role:** {d['role']} · **Hit die:** d{d['hit_die']} · "
            f"**Armor:** {d['armor_training']}  \n**Primary:** {', '.join(d['primary_abilities'])} · "
            f"**Saves:** {', '.join(d['saving_throws'])}{magic}\n\n**Features**\n{feats}",
            entity_id=e["id"],
        )

    for e in store.list_entities("region"):
        d = e["data"]
        towns = [t["name"] for t in store.list_entities("settlement") if t["data"]["region_id"] == e["id"]]
        store.add_lore(
            e["name"],
            "region",
            f"{d['description']}\n\n**Land:** {d['biome']} in the {d['location']} · **Danger:** {d['danger_level']}/5"
            + (f"\n\n**Settlements**\n{_list(towns)}" if towns else ""),
            entity_id=e["id"],
        )

    for e in store.list_entities("faction"):
        d = e["data"]
        rivals = ", ".join(name(r) for r in d.get("rival_ids", [])) or "none known"
        store.add_lore(
            e["name"],
            "faction",
            f"{d['description']}\n\n**Kind:** {d['kind'].replace('_', ' ')} · **Alignment:** {d['alignment']}  \n"
            f"**Seat:** {name(d['home_region_id'])} · **Led by:** {d['leader_name']}, {d['leader_title']}  \n"
            f"**Attitude to outsiders:** {d['attitude_to_outsiders']} · **Rivals:** {rivals}\n\n"
            f"**Known goals**\n{_list(d['goals'])}",
            entity_id=e["id"],
        )

    for e in store.list_entities("settlement"):
        d = e["data"]
        ruler = name(d.get("ruling_faction_id")) or "independent"
        peoples = ", ".join(name(r) for r in d["race_ids"])
        store.add_lore(
            e["name"],
            "settlement",
            f"{d['description']}\n\n**{d['kind'].title()}** in {name(d['region_id'])} · **Ruled by:** {ruler}  \n"
            f"**Peoples:** {peoples}\n\n**Notable places**\n{_list(d['notable_places'])}",
            entity_id=e["id"],
        )

    for e in store.list_entities("poi"):
        d = e["data"]
        store.add_lore(
            e["name"],
            "location",
            f"{d['description']}\n\n**{d['kind'].title()}** in {name(d['region_id'])} · **Danger:** {d['danger_level']}/5\n\n"
            f"**Rumor:** {d['rumor']}",
            entity_id=e["id"],
            discovered=d["region_id"] == start_region,
        )

    for e in store.list_entities("npc"):
        d = e["data"]
        bits: list[Any] = [
            f"**{d['occupation']}** in {name(d['settlement_id'])} · {name(d['race_id'])} · {d['alignment']}",
        ]
        if d.get("faction_id"):
            bits.append(f"**Faction:** {name(d['faction_id'])}")
        if d.get("appearance"):
            bits.append(d["appearance"])
        if d.get("personality"):
            bits.append(f"**Manner.** {d['personality']}")
        store.add_lore(
            e["name"],
            "npc",
            "\n\n".join(bits),
            entity_id=e["id"],
            discovered=d["settlement_id"] == start_id,
        )

    for hook in opening.get("hooks", []):
        store.add_lore(hook["title"], "rumor", hook["summary"], tags=["hook"])
