"""Feats: named passives on accessories (rings, earrings, amulets, belts), built from the
status kit's parts (statuses.py).

A fight feat is a buff status the hero starts every fight with: its parts say what it does
and the kit prices it, so its stacks (or its percent) are sized to the accessory's budget
like a card. An outside feat adds to checks, gold or XP. Rarity scales a feat's strength;
rare and better accessories carry two feats, and a unique one's first feat is its
signature, half again as strong.

Which feats an accessory has follows from its id (the same item always has the same ones),
from the options its kind allows.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import catalog as cat
from app.play.cards import statuses as st

ACCESSORIES = ("ring", "earring", "amulet", "belt")
SLOT_COUNT = {"ring": 2, "earring": 2, "amulet": 1, "belt": 1}
SIGNATURE = 1.5
PCT = (10, 13, 16, 20, 24, 28)  # a percent feat by rarity rank (common ... unique)
OUTSIDE_PCT = (2, 3, 4, 6, 8, 10)
CHECKS = (1, 1, 1, 2, 2, 3)


def _def(fid: str, name: str, parts: list[dict[str, Any]], how: str, stacking: str = "add") -> dict[str, Any]:
    d = {
        "id": f"feat_{fid}", "name": name, "word": name.lower(), "kind": "buff", "tags": ["feat", "buff"],
        "stacking": stacking, "fades": {"when": "end", "how": how}, "parts": parts, "price": None, "like": None,
    }  # fmt: skip
    d["price"] = st.price(d)
    d["text"] = st.rules_text(d)
    return d


# Fight feats: (name, parts, fades, stacking, sized by "stacks" or "pct")
FIGHT: dict[str, tuple[str, list[dict[str, Any]], str, str, str]] = {
    "iron_hide": ("Iron Hide", [{"part": "sturdy", "pct": 10}], "never", "once", "pct"),
    "battle_fury": ("Battle Fury", [{"part": "fiercer", "pct": 10}], "never", "once", "pct"),
    "heavy_hand": ("Heavy Hand", [{"part": "stronger"}], "never", "add", "stacks"),
    "regrowth": ("Regrowth", [{"part": "mend"}], "one", "add", "stacks"),
    "bulwark": ("Bulwark", [{"part": "shield"}], "one", "add", "stacks"),
    "keen_eye": ("Keen Eye", [{"part": "more_cards", "n": 1}], "all", "once", "once"),
}
# Outside feats: (name, what, sized by)
OUTSIDE: dict[str, tuple[str, str]] = {
    "lucky": ("Lucky", "check"),
    "prospector": ("Prospector", "gold"),
    "quick_study": ("Quick Study", "xp"),
}
OPTIONS: dict[str, tuple[str, ...]] = {
    "ring": ("heavy_hand", "battle_fury", "lucky", "prospector"),
    "earring": ("keen_eye", "quick_study", "lucky", "regrowth"),
    "amulet": ("bulwark", "regrowth", "iron_hide", "quick_study"),
    "belt": ("iron_hide", "bulwark", "heavy_hand", "prospector"),
}


def _budget(level: int, item: dict[str, Any], share: float) -> float:
    return cat.budget(1, level) * cat.rarity_factor(item) * share


def make(fid: str, level: int, item: dict[str, Any], share: float = 1.0) -> dict[str, Any]:
    """One feat as this item gives it to a hero of this level."""
    rank = min(5, cat.rarity_rank(item))
    if fid in OUTSIDE:
        name, what = OUTSIDE[fid]
        if what == "check":
            n = max(1, round(CHECKS[rank] * share))
            text = f"+{n} to checks."
        else:
            n = max(1, round(OUTSIDE_PCT[rank] * share))
            text = f"+{n}% {'gold' if what == 'gold' else 'XP'} from fights."
        return {"id": fid, "name": name, "kind": "outside", "what": what, "n": n, "text": text, "source": item.get("name", "")}
    name, parts, how, stacking, sized = FIGHT[fid]
    parts = [dict(p) for p in parts]
    n = 1
    if sized == "pct":
        for p in parts:
            p["pct"] = min(st.BOUNDS["pct"][1], round(PCT[rank] * share))
    d = _def(fid, name, parts, how, stacking)
    if sized == "stacks":
        n = max(1, min(st.MAX_STACKS, round(_budget(level, item, share) / d["price"])))
    text = f"Start each fight {name}: " + d["text"] + (f" ({n} stacks)" if n > 1 else "")
    return {"id": fid, "name": name, "kind": "fight", "def": d, "n": n, "text": text, "source": item.get("name", "")}


def of_item(item: dict[str, Any], level: int) -> list[dict[str, Any]]:
    """The feats an accessory gives: one, two from rare up, a signature on a unique."""
    kind = item.get("kind")
    if kind not in OPTIONS:
        return []
    rank = cat.rarity_rank(item)
    count = 2 if rank >= 2 else 1
    picks = cat._pick(item, OPTIONS[kind], count)
    out = []
    for i, fid in enumerate(picks):
        out.append(make(fid, level, item, SIGNATURE if rank >= 5 and i == 0 else 1.0))
    return out


def of(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Every feat the hero's worn accessories give."""
    level = int(sheet.get("level", 1))
    out: list[dict[str, Any]] = []
    for item in sheet.get("inventory") or []:
        if item.get("equipped") and item.get("kind") in OPTIONS:
            out += of_item(item, level)
    return out


def bonus(sheet: dict[str, Any], what: str) -> int:
    """What the hero's outside feats add: checks (points), gold or XP (percent)."""
    return sum(f["n"] for f in of(sheet) if f["kind"] == "outside" and f["what"] == what)


def value(feat: dict[str, Any], level: int = 1) -> float:
    """A fight feat's worth on the card curve (for card power)."""
    if feat["kind"] != "fight":
        return 0.0
    d = feat["def"]
    return float(d["price"]) * int(feat["n"]) if d["stacking"] != "once" else float(d["price"])
