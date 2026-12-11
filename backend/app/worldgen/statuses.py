"""The world's own statuses (world setting "Invented statuses").

The world model invents them once, at world creation, from the game's kit of parts
(app/play/cards/statuses.py). Code checks each one (``check_all``): unknown parts are
dropped, numbers clamped, the turn rule kept, and anything too strong or doing nothing in a
fight is left out, with a note the player sees at the review and in the codex. What passes
is kept in world meta "statuses" and stands in for the game's own in every fight.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import statuses as st
from app.storage.world_store import WorldStore

META = "statuses"
NOTES = "statuses_notes"


def settle(store: WorldStore, gen: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Check the model's statuses and keep what passes (world meta)."""
    raws = [_flat(x) for x in (gen or {}).get("statuses", [])]
    defs, notes = st.check_all(raws)
    store.set_world_meta(META, defs)
    store.set_world_meta(NOTES, notes)
    return defs


def add(store: WorldStore, gen: dict[str, Any] | None, continent: int) -> list[dict[str, Any]]:
    """A new continent's own statuses, checked like the first and added to the world's."""
    have = of(store)
    taken = {d["id"] for d in have}
    new: list[dict[str, Any]] = []
    notes = list(store.get_world_meta(NOTES) or [])
    for raw in [_flat(x) for x in (gen or {}).get("statuses", [])]:
        if len(have) + len(new) >= st.MAX_WORLD:
            break
        d, why = st.check(raw, taken)
        notes += why
        if d:
            d["continent"] = continent
            new.append(d)
            taken.add(d["id"])
    store.set_world_meta(META, have + new)
    store.set_world_meta(NOTES, notes)
    return new


def _flat(raw: dict[str, Any]) -> dict[str, Any]:
    out = dict(raw)
    if out.get("linger") == "none":
        out["linger"] = None
    return out


def of(store: WorldStore) -> list[dict[str, Any]]:
    """The world's invented statuses (empty with the setting off)."""
    return store.get_world_meta(META) or []


def codex(store: WorldStore) -> None:
    """One codex entry listing every status in the world, the game's own included."""
    defs = of(store)
    if not defs:
        return
    lines = ["Statuses that fighters suffer or enjoy in this world. The game writes what each does."]
    for d in defs:
        plain = st.BASE[d["like"]]["id"]
        lines.append(f"\n**{d['name']}** (in place of {plain}). *{d.get('flavor') or ''}*\n\n{d['text']}")
    replaced = {d["like"] for d in defs}
    kept = [k for k in st.BASE if k not in replaced]
    if kept:
        lines.append("\nAs anywhere: " + "; ".join(f"**{k.capitalize()}**: {st.STATUSES[k]}" for k in kept))
    notes = store.get_world_meta(NOTES) or []
    if notes:
        lines.append("\n*Left out or changed by the game's checks:* " + "; ".join(notes))
    store.add_lore("Afflictions and blessings", "status", "\n".join(lines), tags=["statuses"])
