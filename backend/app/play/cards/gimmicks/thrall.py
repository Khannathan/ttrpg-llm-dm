"""Thrall: a bound servant with its own HP fights beside the hero.

It joins every fight as a small ally in the hero's row with one Action a turn (it strikes
by itself), and foes can hit it. The hero's cards command it to strike now, feed it (it
heals, grows and hits harder), raise it again, have it guard, or sacrifice it for a burst;
a fallen thrall reforms at half HP at the start of its master's next turn.

**Bond** carries over: points for each fight it ends standing, for Feed cards played (at
most 3 a fight) and 5 for an elite or boss fight. Rank n needs 6 x n more points, capped at
one rank per 5 hero levels; each rank adds 8% to its HP and strike, and at ranks 3, 6 and 9
it learns Guarding, Cleave and Bursting.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.recipes import R, S, dmg, draw, fx, grd, sts, wrd

HP_SHARE = 0.15  # of its master's max HP
REND_SHARE = 0.2  # its own strike, as a share of a 1-cost card
BOND_PER_RANK = 6
FEED_POINTS_MAX = 3
BIG_FIGHT_POINTS = 5
REFORM_SHARE = 0.5  # its max HP halves each time it reforms
BURST_SHARE = 0.25  # Bursting: this share of its max HP to every foe when it falls
LOST_THRALL = 4.0  # what losing it for a turn is worth (a sacrifice's price)


def _thrall(battle: dict[str, Any], h: dict[str, Any]) -> dict[str, Any] | None:
    uid = gm.state(h).get("thrall")
    return next((f for f in battle["fighters"] if f["id"] == uid), None)


def _up(m: dict[str, Any] | None) -> bool:
    return bool(m) and m["hp"] > 0 and not m.get("out")


def _p(level: int) -> float:
    from app.play.cards.catalog import power

    return power(level)


# ---- its effects -----------------------------------------------------------------------------


def _command(battle, rng, h, e, aimed, card) -> None:
    from app.play.cards import engine as eng

    m = _thrall(battle, h)
    if not _up(m):
        return
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        eng._hit(battle, m, f, int(e.get("amount", 1)), attack=True, card=card.get("name"))


def _feed(battle, rng, h, e, aimed, card) -> None:
    from app.play.cards import engine as eng
    from app.play.cards import statuses as st

    m = _thrall(battle, h)
    if not _up(m):
        return
    amount = int(e.get("amount", 1))
    room = m["max_hp"] - m["hp"]
    m["hp"] += min(room, amount)
    if amount > room:  # what it can't heal, it grows (by half of it)
        m["max_hp"] += (amount - room) // 2
        m["hp"] += (amount - room) // 2
    st.add(m["statuses"], "might", 1)
    gm.state(h)["fed"] = int(gm.state(h).get("fed", 0)) + 1
    eng._log(battle, "feed", actor=h["name"], target=m["name"], amount=amount)


def _sacrifice(battle, rng, h, e, aimed, card) -> None:
    from app.play.cards import engine as eng

    m = _thrall(battle, h)
    if not _up(m):
        return
    eng._log(battle, "sacrifice", actor=h["name"], target=m["name"])
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        eng._hit(battle, m, f, int(e.get("amount", 1)), attack=False, card=card.get("name"), pierce=True)
    if eng.alive(m):
        m["hp"] = 0
        eng._down(battle, m)


def _raise(battle, rng, h, e, aimed, card) -> None:
    from app.play.cards import engine as eng

    m = _thrall(battle, h)
    if not m or m.get("out"):
        return
    amount = int(e.get("amount", 1))
    if m["hp"] <= 0:
        m["hp"] = min(m["max_hp"], amount)
        eng._log(battle, "reform", target=m["name"])
    else:
        m["hp"] = min(m["max_hp"], m["hp"] + amount)


def _guard(battle, rng, h, e, aimed, card) -> None:
    from app.play.cards import engine as eng
    from app.play.cards import statuses as st

    m = _thrall(battle, h)
    if not _up(m):
        return
    m["guard"] = min(m["guard"] + int(e.get("amount", 1)), eng.DEFENSE_CAP * m["max_hp"])
    st.add(m["statuses"], "taunting")
    eng.retarget_taunts(battle, m)
    eng._log(battle, "guard", actor=h["name"], target=m["name"], amount=int(e.get("amount", 1)))


EFFECTS = {
    "command": gm.Effect(lambda e, lv: 1.15 * int(e.get("amount", 0)),
                         lambda e: f"Your thrall strikes for {e.get('amount', 0)}.", _command, on_foe=True, damage=True),
    "feed": gm.Effect(lambda e, lv: 1.1 * int(e.get("amount", 0)) + 3.0 * _p(lv),
                      lambda e: f"Feed your thrall: it heals {e.get('amount', 0)} (past full, it grows by half the rest) and gains Might 1.", _feed),
    "sacrifice": gm.Effect(lambda e, lv: 0.8 * int(e.get("amount", 0)) - LOST_THRALL * _p(lv),
                           lambda e: f"Sacrifice your thrall: it deals {e.get('amount', 0)} damage, ignoring Guard, "
                           "then falls (it reforms next turn).", _sacrifice, on_foe=True, damage=True),
    "raise": gm.Effect(lambda e, lv: 0.9 * int(e.get("amount", 0)),
                       lambda e: f"Raise your fallen thrall with {e.get('amount', 0)} HP, or heal it that much.", _raise),
    "thrall_guard": gm.Effect(lambda e, lv: 1.1 * int(e.get("amount", 0)) + 1.0,
                              lambda e: f"Your thrall gains {e.get('amount', 0)} Guard and draws the foes' attacks.", _guard),
}  # fmt: skip


def cmd(s: float = 1.0) -> dict[str, Any]:
    return {"do": "command", "amount": S(s)}


def feed(s: float = 1.0) -> dict[str, Any]:
    return {"do": "feed", "amount": S(s)}


G = "thrall"


def T(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="", **x):  # noqa: ANN001
    return R(f"thrall.{key}", name, type_, cost, target, effects, kw, rarity, ("thrall",), gimmick=G, lane=lane, **x)


RECIPES = [
    T("rise-and-rend", "Rise and Rend", "spell", 1, "foe", [cmd()], ("reach",)),
    T("feed-the-bond", "Feed the Bond", "spell", 1, "self", [feed()], lane="feed"),
    T("pack-strike", "Pack Strike", "attack", 1, "foe", [dmg(0.5), cmd(0.5)]),
    T("bone-wall", "Bone Wall", "guard", 1, "self", [grd(0.5), {"do": "thrall_guard", "amount": S(0.5)}], lane="guard"),
    T("harrow", "Harrow", "spell", 0, "foe", [cmd()], ("reach",)),
    T("grave-chill", "Grave Chill", "spell", 1, "foe", [cmd(0.6), sts("frightened", 0.15)], ("reach",)),
    T("offering", "Offering", "spell", 1, "self", [feed(0.6), draw(1)], lane="feed"),
    T("blood-feast", "Blood Feast", "spell", 0, "self", [feed()], hp=3, rarity="uncommon", lane="feed"),
    T("unleash", "Unleash", "spell", 2, "foe", [cmd(0.5), cmd(0.5)], ("reach",), rarity="uncommon"),
    T("dark-offering", "Dark Offering", "spell", 1, "all_foes", [{"do": "sacrifice", "amount": S()}], ("reach",), rarity="uncommon", lane="sacrifice"),
    T("rise-again", "Rise Again", "spell", 1, "self", [{"do": "raise", "amount": S(0.7)}, draw(1)], rarity="uncommon", lane="sacrifice"),
    T("shared-hunger", "Shared Hunger", "attack", 1, "foe", [dmg(0.6), feed(0.4)], ("drain",), rarity="uncommon", lane="feed"),
    T("ward-of-bone", "Ward of Bone", "spell", 1, "self", [wrd(0.5), {"do": "thrall_guard", "amount": S(0.5)}], rarity="uncommon", lane="guard"),
    T("call-of-the-grave", "Call of the Grave", "spell", 2, "all_foes", [cmd()], ("reach",), rarity="rare"),
    T("final-rite", "Final Rite", "spell", 2, "all_foes", [{"do": "sacrifice", "amount": S()}, draw(2)], ("reach",), rarity="rare", lane="sacrifice"),
    T("gorge", "Gorge", "spell", 1, "self", [feed(), fx("next_turn", effects=[{"do": "draw", "n": 1}])], ("fade",), rarity="rare", lane="feed"),
]  # fmt: skip


class Thrall(gm.Gimmick):
    id = G
    name = "Thrall"
    resource = "Thrall"
    blurb = ("A bound servant with its own HP fights beside you. Command it to strike, feed it to grow, or "
             "sacrifice it for a burst; it reforms weaker after it falls. Its Bond grows between fights.")  # fmt: skip
    widget = "minion"
    roles = ("caster", "hybrid", "support")
    lanes = {"feed": "Grow the thrall into a brute", "sacrifice": "Spend it for bursts and raise it again",
             "guard": "Let it take the blows for you"}  # fmt: skip
    twists = {"twin": "A second, smaller thrall", "bursting": "It explodes when it falls",
              "warden": "It guards you each turn"}  # fmt: skip
    starters = ("thrall.rise-and-rend", "thrall.feed-the-bond")
    effects = EFFECTS
    recipes = RECIPES
    grows = True

    def rank(self, growth: dict[str, Any], level: int) -> int:
        return gm.rank_of(int(growth.get("points", 0)), BOND_PER_RANK, gm.rank_cap(level))

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        from app.play.cards import catalog as cat
        from app.play.cards import engine as eng

        level = int(h.get("level", 1))
        rank = self.rank(growth, level)
        mult = 1 + gm.GROWTH_PER_RANK * rank
        hp = max(4, round(h["max_hp"] * HP_SHARE * mult))
        rend = max(1, round(cat.budget(1, level) * REND_SHARE * mult))
        name = growth.get("name") or f"{h['name'].split()[0]}'s thrall"
        target = "row" if rank >= 6 else "foe"
        deck = [cat.card("thrall:rend", "Rend", "attack", 1, target, [{"do": "damage", "amount": rend}], source="thrall")
                for _ in range(3)]  # fmt: skip
        if rank >= 3:  # Guarding
            deck.append(cat.card("thrall:interpose", "Interpose", "guard", 1, "self",
                                 [{"do": "guard", "amount": max(1, round(rend * 1.2))}], ["taunt"], source="thrall"))  # fmt: skip
        m = eng.hero(name, hp, hp, deck, uid=f"{h['id']}-thrall", row="front", controlled="ai", role="martial", level=level)
        m["minion"] = h["id"]
        m["helper"] = True
        m["max_actions"] = 1
        m["bursting"] = rank >= 9 or gm.twist(h) == "bursting"
        m["draw"] = [dict(c) for c in m["deck"]]
        rng.shuffle(m["draw"])
        battle["fighters"].insert(battle["fighters"].index(h) + 1, m)
        gm.state(h).update(thrall=m["id"], fed=0, rank=rank, rend=rend)
        eng._log(battle, "summon", actor=h["name"], target=name)
        if gm.twist(h) == "twin":  # a second, smaller thrall: half its HP and bite, and it stays down
            from app.play.cards.gimmicks._common import summon

            small = max(1, rend // 2)
            twin_deck = [cat.card("thrall:nip", "Nip", "attack", 1, "foe", [{"do": "damage", "amount": small}], source="thrall")
                         for _ in range(3)]  # fmt: skip
            twin = summon(battle, h, "twin", f"{name} (twin)", max(2, hp // 2), twin_deck, rng)
            eng._log(battle, "summon", actor=h["name"], target=twin["name"])

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        m = _thrall(battle, h)
        if gm.twist(h) == "warden" and _up(m):  # it guards its master each turn
            amount = int(gm.state(h).get("rend", 1))
            h["guard"] = min(h["guard"] + amount, eng.DEFENSE_CAP * h["max_hp"])
            eng._log(battle, "guard", actor=m["name"], target=h["name"], amount=amount)
        if m and m["hp"] <= 0 and not m.get("out"):
            m["max_hp"] = max(1, round(m["max_hp"] * REFORM_SHARE))  # each time it reforms, weaker
            m["hp"] = m["max_hp"]
            m["guard"], m["statuses"] = 0, {}
            eng._log(battle, "reform", target=m["name"])

    def minion_down(self, battle, h, m) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        if m.get("bursting"):
            amount = max(1, round(m["max_hp"] * BURST_SHARE))
            for f in eng.foes(battle):
                eng._hit(battle, m, f, amount, attack=False, label="burst", pierce=True)

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        m = _thrall(battle, h)
        return {"kind": "minion", "label": self.resource, "name": m["name"] if m else "",
                "hp": m["hp"] if m else 0, "max_hp": m["max_hp"] if m else 0,
                "rank": gm.state(h).get("rank", 0), "fallen": not _up(m)}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(e.get("amount", 0)) if _up(_thrall(battle, h)) else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        m = _thrall(battle, h)
        dos = {e["do"] for e in card.get("effects", [])}
        if not _up(m) and dos & {"command", "feed", "sacrifice", "thrall_guard"}:
            return -50.0  # nothing to command
        if "sacrifice" in dos and m and m["hp"] > m["max_hp"] * 0.5 and len(battle["fighters"]) < 6:
            return -6.0  # keep a healthy thrall unless the foes are many
        if "raise" in dos:
            return 8.0 if not _up(m) else -2.0
        return 0.0

    # ---- Bond ----
    def after_fight(self, sheet, h, battle) -> list[str]:  # noqa: ANN001
        g = gm.growth(sheet, self.id)
        level = int(sheet.get("level", 1))
        before = self.rank(g, level)
        m = _thrall(battle, h)
        points = (1 if _up(m) and battle["status"] == "victory" else 0) + min(FEED_POINTS_MAX, int(gm.state(h).get("fed", 0)))
        if battle["status"] == "victory" and any(f.get("threat") in ("elite", "boss") for f in battle["fighters"] if f["side"] == "foe"):
            points += BIG_FIGHT_POINTS
        if not points:
            return []
        g["points"] = int(g.get("points", 0)) + points
        after = self.rank(g, level)
        if after > before:
            learned = {3: " It learns Guarding.", 6: " Its strikes now cleave a whole row.", 9: " It will burst when it falls."}
            return [f"Your thrall's Bond grows to rank {after}.{learned.get(after, '')}"]
        return []

    def describe_growth(self, sheet) -> dict[str, Any]:  # noqa: ANN001
        g = gm.growth(sheet, self.id)
        level = int(sheet.get("level", 1))
        rank, cap = self.rank(g, level), gm.rank_cap(level)
        return {"label": "Bond", "rank": rank, "cap": cap, "points": int(g.get("points", 0)),
                "next": gm.points_for(rank + 1, BOND_PER_RANK) if rank < gm.MAX_RANK else None,
                "text": f"+{round(gm.GROWTH_PER_RANK * 100 * rank)}% thrall HP and strike"}  # fmt: skip


gm.register(Thrall())
