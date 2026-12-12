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


def summon(battle: dict[str, Any], h: dict[str, Any], suffix: str, name: str, hp: int,
           deck: list[dict[str, Any]], rng, row: str = "front") -> dict[str, Any]:  # noqa: ANN001  # fmt: skip
    """A minion that fights beside its master (a thrall, a banner squire): one Action a
    turn, played by the game, gone when its master falls."""
    from app.play.cards import engine as eng

    m = eng.hero(name, hp, hp, deck, uid=f"{h['id']}-{suffix}", row=row, controlled="ai", role="martial",
                 level=int(h.get("level", 1)))  # fmt: skip
    m["minion"] = h["id"]
    m["helper"] = True
    m["max_actions"] = 1
    m["draw"] = [dict(c) for c in m["deck"]]
    rng.shuffle(m["draw"])
    battle["fighters"].insert(battle["fighters"].index(h) + 1, m)
    return m


def hand_card(h: dict[str, Any], c: dict[str, Any]) -> None:
    from app.play.cards import engine as eng

    if len(h["hand"]) < eng.MAX_HAND:
        h["hand"].append(c)


# ---- small things subclass twists do ----------------------------------------------------------


def heal(battle: dict[str, Any], who: dict[str, Any], amount: int, by: dict[str, Any] | None = None) -> int:
    from app.play.cards import engine as eng

    healed = max(0, min(int(amount), who["max_hp"] - who["hp"]))
    if healed and eng.alive(who):
        who["hp"] += healed
        eng._log(battle, "heal", actor=(by or who)["name"], target=who["name"], amount=healed)
    return healed


def guard(battle: dict[str, Any], who: dict[str, Any], amount: int, by: dict[str, Any] | None = None) -> None:
    from app.play.cards import engine as eng

    if amount > 0 and eng.alive(who):
        who["guard"] = min(who["guard"] + int(amount), eng.DEFENSE_CAP * who["max_hp"])
        eng._log(battle, "guard", actor=(by or who)["name"], target=who["name"], amount=int(amount))


def draw(battle: dict[str, Any], h: dict[str, Any], n: int, rng) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    eng._draw(h, n, rng, battle)


def status(battle: dict[str, Any], who: dict[str, Any], name: str, n: int) -> None:
    from app.play.cards import engine as eng
    from app.play.cards import statuses as st

    if n > 0 and eng.alive(who):
        st.add(who["statuses"], name, n, eng._defs(battle))


def share(h: dict[str, Any], frac: float) -> int:
    """A share of the fighter's max HP, at least 1."""
    return max(1, round(h["max_hp"] * frac))


def small(h: dict[str, Any], n: float = 1.0) -> int:
    """A small number for a twist: n x the level's power, at least 1."""
    return max(1, round(n * p(int(h.get("level", 1)))))
