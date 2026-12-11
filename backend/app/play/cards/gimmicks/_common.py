"""Small helpers the gimmick modules share."""

from __future__ import annotations

from typing import Any

from app.play.cards.recipes import R


def p(level: int) -> float:
    from app.play.cards.catalog import power

    return power(level)


def maker(gid: str):  # noqa: ANN201
    """A recipe writer for one gimmick: ``T(key, name, type, cost, target, effects, kw, rarity, lane)``."""

    def T(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="", **x):  # noqa: ANN001
        return R(f"{gid}.{key}", name, type_, cost, target, effects, kw, rarity, (gid,), gimmick=gid, lane=lane, **x)

    return T


def bump(s: dict[str, Any], key: str, n: int, top: int | None = None) -> int:
    s[key] = max(0, int(s.get(key, 0)) + int(n))
    if top is not None:
        s[key] = min(top, s[key])
    return s[key]


def scaled(amount: int, mult: float) -> int:
    return max(0, round(amount * mult)) if amount > 0 else amount
