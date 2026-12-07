"""Jobs: townsfolk who want things gathered or made, posted fresh each game day.

All code, no model call: a job names someone who lives in the settlement, what they want
and how many, and pays in gold, skill XP and a little standing with the town. The first
hero to hand the goods in takes the job. Towns and cities have a craft guild, whose jobs
are bigger and pay a quarter more.
"""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any

from app.skills import catalog as cat
from app.skills import recipes as rcp

DONE = "jobs_done"  # world meta: job id -> who did it
SIZE = {"hamlet": 1, "outpost": 1, "village": 1, "town": 2, "fortress": 2, "city": 3, "capital": 3}
TOP_TIER = {"hamlet": 1, "outpost": 1, "village": 1, "town": 2, "fortress": 3, "city": 3, "capital": 4}
GUILD_KINDS = ("town", "city", "capital")
GUILD_BONUS = 1.25
WHY = {
    "mining": "for the forge", "woodcutting": "to mend the stockade", "fishing": "for the market",
    "herbalism": "for the healer's stores", "hunting": "for the tanner", "smithing": "for the watch",
    "cooking": "for travellers at the inn", "crafting": "for a wedding gift", "alchemy": "for the sick",
    "woodworking": "for the hunters",
}  # fmt: skip


def has_guild(town: dict[str, Any]) -> bool:
    return (town.get("data") or {}).get("kind") in GUILD_KINDS


def _wants(store: Any, rng: random.Random, top: int) -> dict[str, Any]:
    """Something gathered or made, at a tier this town deals in."""
    tier = rng.randint(0, top)
    if rng.random() < 0.5:
        s = rng.choice([x for x in cat.SKILLS if x["group"] == "gathering"])
        return {"skill": s["id"], "tier": tier, "name": rcp.input_name(store, s["material"], tier),
                "qty": rng.choice([5, 8, 10, 15]), "price": cat.TIER_PRICE[tier], "xp_each": cat.TIER_XP[tier]}  # fmt: skip
    r = rng.choice([r for r in rcp.RECIPES.values() if r["tier"] == tier])
    sample = rcp.make_output(store, r, "")
    gear = r["out"]["type"] == "gear"
    return {"skill": r["skill"], "tier": tier, "name": rcp.output_name(store, r),
            "qty": 1 if gear else rng.choice([3, 5, 8]), "price": int(sample["price"]), "xp_each": r["xp"]}  # fmt: skip


def board(store: Any, town: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """Today's jobs in this settlement (the same for everyone)."""
    kind = (town.get("data") or {}).get("kind", "village")
    rng = random.Random(f"{store.get_world_meta('seed')}:{town['id']}:{day}:jobs")
    people = [e for e in store.list_entities("npc") if (e.get("data") or {}).get("settlement_id") == town["id"]]
    done = store.get_world_meta(DONE) or {}
    guild = has_guild(town)
    out = []
    for n in range(SIZE.get(kind, 1) + (1 if guild else 0)):
        want = _wants(store, rng, TOP_TIER.get(kind, 1))
        if guild:
            want["qty"] = max(1, round(want["qty"] * 1.5)) if want["qty"] > 1 else 1
        giver = rng.choice(people)["name"] if people and not (guild and n == 0) else (f"The {town['name']} craft guild" if guild else "The headman")
        pay = round(want["price"] * want["qty"] * 1.6 * (GUILD_BONUS if guild else 1)) + 5
        job_id = f"{town['id']}:{day}:{n}"
        out.append({
            "id": job_id,
            "giver": giver,
            "guild": guild and n == 0,
            "text": f"{giver} wants {want['qty']} × {want['name']} {WHY.get(want['skill'], '')}.".replace(" .", "."),
            "item": want["name"],
            "qty": want["qty"],
            "skill": want["skill"],
            "skill_name": cat.skill(store, want["skill"])["name"],
            "gold": pay,
            "xp": round(want["xp_each"] * want["qty"] * 0.5 * cat.pace(store)),
            "done_by": done.get(job_id),
        })  # fmt: skip
    return out


def _count(sheet: dict[str, Any], name: str) -> int:
    return sum(int(i["qty"]) for i in sheet.get("inventory", []) if i["name"] == name and not i.get("equipped"))


def with_counts(jobs: list[dict[str, Any]], sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**j, "have": _count(sheet, j["item"])} for j in jobs]


def hand_in(store: Any, town: dict[str, Any], day: int, sheet: dict[str, Any], job_id: str) -> dict[str, Any]:
    """Give the goods, take the pay. Raises SkillError if it can't be done."""
    from app.play import reputation as rep_
    from app.rules import items as itm
    from app.skills.training import SkillError

    job = next((j for j in board(store, town, day) if j["id"] == job_id), None)
    if not job:
        raise SkillError("That job is gone")
    if job["done_by"]:
        raise SkillError(f"{job['done_by']} already did that one")
    if _count(sheet, job["item"]) < job["qty"]:
        raise SkillError(f"You need {job['qty']} × {job['item']}")
    left = job["qty"]
    for item in [i for i in sheet.get("inventory", []) if i["name"] == job["item"] and not i.get("equipped")]:
        n = min(left, int(item["qty"]))
        itm.remove_item(sheet, item["id"], n)
        left -= n
        if not left:
            break
    sheet["gold"] = int(sheet.get("gold", 0)) + job["gold"]
    xp_map = sheet.setdefault("skill_xp", {})
    xp_map[job["skill"]] = xp_map.get(job["skill"], 0) + job["xp"]
    done = dict(store.get_world_meta(DONE) or {})
    done = {k: v for k, v in done.items() if int(k.split(":")[-2]) >= day - 7}  # forget old days
    done[job_id] = sheet.get("name", "someone")
    store.set_world_meta(DONE, done)
    rep_.apply_changes(store, [SimpleNamespace(who=town["name"], change=1, reason=f"did a job for {job['giver']}")], day)
    return job
