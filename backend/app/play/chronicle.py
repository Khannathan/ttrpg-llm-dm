"""The world's chronicle: what everyone in a shared world hears about.

Built on the event log (``events`` with scope "world"). Code records the deeds worth
telling (a boss slain, a quest finished, a hero fallen, a town founded, a region taken,
a milestone level) and every day's world news. The chronicle is one line per event,
written by code, with where and on which day it happened. Later stages feed it to the DM
and the News panel; ``GET /api/worlds/{id}/chronicle`` serves it.
"""

from __future__ import annotations

from typing import Any

from app.storage.world_store import ADVENTURE, HERO, WorldStore

MILESTONE_EVERY = 10  # levels: reaching 10, 20, 30... is news


def hero_name(store: WorldStore, hero_id: str | None = None) -> str:
    """The name of the hero this request acts as (or of ``hero_id``)."""
    hid = hero_id or HERO.get() or ADVENTURE.get()
    hero = store.get_character(hid) if hid else None
    return (hero or {}).get("name") or "An adventurer"


def _here(store: WorldStore) -> Any:
    return (store.get_meta("party") or {}).get("hex")


def record(
    store: WorldStore, kind: str, text: str, payload: dict[str, Any] | None = None, hex: Any = None
) -> int:
    """Put one deed in the chronicle (where the party stands, unless ``hex`` says)."""
    return store.log_event(kind, payload or {}, scope="world", text=text, hex=hex if hex is not None else _here(store))


def recent(store: WorldStore, limit: int = 30, after_id: int = 0) -> list[dict[str, Any]]:
    """Newest first: id, kind, text, day, hex, and whose deed it was."""
    return [
        {k: e[k] for k in ("id", "kind", "text", "day", "hex", "hero_id")}
        for e in store.chronicle(limit=limit, after_id=after_id)
    ]


# ---- the deeds ------------------------------------------------------------------------


def quest_done(store: WorldStore, quest: dict[str, Any]) -> None:
    giver = quest.get("giver") or ""
    record(
        store, "quest_completed",
        f"{hero_name(store)} finished “{quest.get('title', 'a quest')}”" + (f" for {giver}." if giver else "."),
        {"quest_id": quest.get("id"), "job_id": quest.get("job_id")},
    )


def boss_slain(store: WorldStore, boss: dict[str, Any], world_boss: bool = False) -> None:
    what = "the world boss " if world_boss else ""
    record(store, "boss_slain", f"{hero_name(store)} slew {what}{boss.get('name', 'a great foe')}.",
           {"boss_id": boss.get("id"), "world": world_boss}, hex=boss.get("hex"))


def fallen(store: WorldStore, character: dict[str, Any], foes: str) -> None:
    record(store, "hero_fallen", f"{character['name']} fell to {foes}; their story is over.",
           {"character_id": character["id"]})


def level_reached(store: WorldStore, character: dict[str, Any], level: int) -> None:
    if level % MILESTONE_EVERY == 0:
        record(store, "milestone", f"{character['name']} reached level {level}.",
               {"character_id": character["id"], "level": level})


def artifact_claimed(store: WorldStore, character: dict[str, Any], item: dict[str, Any], boss: str) -> None:
    record(store, "artifact", f"{character['name']} took {item['name']} from {boss}. Only one exists.",
           {"item_id": item["id"]})


def town_founded(store: WorldStore, name: str, hex: Any) -> None:
    record(store, "town_founded", f"{hero_name(store)} founded {name}.", {"name": name}, hex=hex)


def region_taken(store: WorldStore, region: str, faction: str) -> None:
    record(store, "region_taken", f"{faction} took {region}, with {hero_name(store)}'s army.",
           {"region": region, "faction": faction})


def news(store: WorldStore, items: list[dict[str, Any]]) -> None:
    """The living world's news for the day(s) just passed."""
    for it in items:
        store.log_event("news", {"kind": it.get("kind"), "about": it.get("about", [])}, scope="world",
                        text=str(it.get("text", "")), day=it.get("day"))


HEARD_RADIUS = 8  # hexes: deeds this close are talked about
HEARD_LINES = 3


def heard_near(store: WorldStore, hex_: Any, limit: int = HEARD_LINES) -> str:
    """For the DM: other heroes' deeds near the party, which local people talk about."""
    from app.play import parties
    from app.worldgen.hexmap import hex_distance

    mine = set(parties.players(store, ADVENTURE.get())) if ADVENTURE.get() else set()
    lines = []
    for e in store.chronicle(limit=40):
        if e["kind"] == "news" or (e.get("hero_id") or "") in mine or not e.get("text"):
            continue
        if hex_ and e.get("hex") and hex_distance(tuple(e["hex"]), tuple(hex_)) > HEARD_RADIUS:
            continue
        if hex_ and not e.get("hex"):
            continue
        lines.append(f"- Day {e.get('day', '?')}: {e['text']}")
        if len(lines) >= limit:
            break
    if not lines:
        return ""
    return "HEARD AROUND HERE (other heroes' deeds; locals may mention them):\n" + "\n".join(lines)
