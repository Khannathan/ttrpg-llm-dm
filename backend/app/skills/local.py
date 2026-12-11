"""Every continent's own materials and recipes.

Each new continent has its own metals, woods and fish, one for each of the world's six
tiers (the model names them once, app/worldgen/continents.py). Gathering there yields the
local one; it counts as its tier's metal, wood or fish in every recipe, so nothing in the
game's recipes changes. It also opens the continent's own recipes: 6-10 pieces of gear
smithed or carved only from that continent's materials, each with a gift in a fight (one
of the gear passives) and a rarity a step above what its tier would give.
Local recipes show once a hero has set foot on the continent.

World meta "local_materials": {"<k>": {"metals": [6], "woods": [6], "fish": [6]}};
"local_recipes": [recipe, ...] in the shape of app/skills/recipes.py, with name, passive,
description and ``local`` (the continent).
"""

from __future__ import annotations

from typing import Any

from app.rules import items as itm

KINDS = ("metals", "woods", "fish")
BASES = {  # what each making skill can turn local materials into (from recipes.py)
    "smithing": ("dagger", "mace", "shortsword", "longsword", "warhammer", "rapier", "shield", "chain_shirt",
                 "greataxe", "greatsword", "scale_mail", "chain_mail", "plate"),
    "woodworking": ("quarterstaff", "spear", "shortbow", "shield", "crossbow", "longbow"),
}  # fmt: skip
SKILL_KIND = {"smithing": "metals", "woodworking": "woods"}
RAW_PER_PIECE = 3  # local ore or logs per piece (no local bars: the raw stuff goes straight in)
MAX_RECIPES = 10


def names(store: Any, k: int) -> dict[str, list[str]]:
    return (store.get_world_meta("local_materials") or {}).get(str(k)) or {}


def name_at(store: Any, kind: str, tier: int, hex_: Any) -> str | None:
    """The continent's own metal, wood or fish of this tier where ``hex_`` is."""
    if kind not in KINDS or not hex_:
        return None
    from app.play import tiers

    k = tiers.continent_of(tiers.region_at(store, hex_))
    mine = names(store, k).get(kind) or []
    return mine[tier] if k and 0 <= tier < len(mine) else None


def continent_of(store: Any, kind: str, tier: int, name: str) -> int | None:
    """Which continent a material of this name is local to, if any."""
    for k, mine in (store.get_world_meta("local_materials") or {}).items():
        row = mine.get(kind) or []
        if 0 <= tier < len(row) and row[tier].strip().lower() in name.strip().lower():
            return int(k)
    return None


def settle(store: Any, k: int, mats: dict[str, Any] | None, drafts: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Keep continent ``k``'s materials and turn its recipe drafts into recipes."""
    from app.skills import catalog as cat

    clean = {kind: [" ".join(str(n).split())[:28] for n in (mats or {}).get(kind) or []][: cat.TIERS] for kind in KINDS}
    clean = {kind: row for kind, row in clean.items() if len(row) == cat.TIERS}
    book = dict(store.get_world_meta("local_materials") or {})
    book[str(k)] = clean
    store.set_world_meta("local_materials", book)
    out: list[dict[str, Any]] = []
    taken: set[str] = set()
    for i, d in enumerate((drafts or {}).get("recipes") or []):
        skill = str(getattr(d.get("skill"), "value", d.get("skill")) or "smithing")
        skill = skill if skill in BASES else "smithing"
        base = str(d.get("base") or "").strip().lower().replace(" ", "_")
        if base not in BASES[skill]:
            base = next((b for b in BASES[skill] if b in base or base in b), BASES[skill][i % len(BASES[skill])]) if base else BASES[skill][0]
        tier = max(0, min(cat.TIERS - 1, int(d.get("tier") or 3) - 1))
        name = " ".join(str(d.get("name") or "").split())[:40] or f"Local {itm.BASES[base]['label']}"
        if name.lower() in taken or SKILL_KIND[skill] not in clean:
            continue
        taken.add(name.lower())
        out.append({
            "id": f"local:c{k}:{len(out)}",
            "skill": skill,
            "tier": tier,
            "need": min(cat.MAX_LEVEL, cat.TIER_LEVEL[tier] + 5),
            "inputs": [{"kind": SKILL_KIND[skill], "tier": tier, "qty": RAW_PER_PIECE, "local": k}],
            "out": {"type": "gear", "base": base},
            "xp": cat.TIER_XP[tier] * 2.5,
            "name": name,
            "passive": str(getattr(d.get("passive"), "value", d.get("passive")) or "ward_start"),
            "description": " ".join(str(d.get("description") or "").split())[:300],
            "local": k,
        })  # fmt: skip
        if len(out) >= MAX_RECIPES:
            break
    rows = [r for r in store.get_world_meta("local_recipes") or [] if r.get("local") != k]
    store.set_world_meta("local_recipes", rows + out)
    return out


def recipes(store: Any, only_landed: bool = True) -> list[dict[str, Any]]:
    rows = store.get_world_meta("local_recipes") or []
    if not only_landed:
        return rows
    from app.worldgen import continents as ct

    landed = ct.landed(store)
    return [r for r in rows if r.get("local") in landed]


def codex(store: Any, k: int, land: str) -> None:
    mine = names(store, k)
    rows = [r for r in store.get_world_meta("local_recipes") or [] if r.get("local") == k]
    if not mine and not rows:
        return
    body = [f"*What only {land} yields, and what its makers make of it.*"]
    for kind, label in (("metals", "Metals"), ("woods", "Woods"), ("fish", "Fish")):
        if mine.get(kind):
            body.append(f"**{label}** (tiers 1-6): {', '.join(mine[kind])}")
    for r in rows:
        body.append(f"- **{r['name']}** ({itm.BASES[r['out']['base']]['label']}, tier {r['tier'] + 1}): {r['description']}")
    store.add_lore(f"Crafts of {land}", "item", "\n\n".join(body), discovered=False, tags=[land.lower()])
