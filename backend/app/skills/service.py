"""Skills in play: settling training, telling the story log, and the world's ticker."""

from __future__ import annotations

import random
import time
from types import SimpleNamespace
from typing import Any

from app.skills import training as trn


def save(store: Any, sheet: dict[str, Any]) -> None:
    data = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], data, owner=sheet["owner"], character_id=sheet["id"])


def settle(store: Any, hero_id: str, now: float | None = None, rng: random.Random | None = None) -> list[dict[str, Any]]:
    """Settle a hero's training up to now, save it, and note level-ups, a stop, or getting
    caught in their story log. Returns the events."""
    from app.play import adventures, parties, shop
    from app.play import reputation as rep_

    sheet = store.get_character(hero_id)
    if not sheet or not trn.active(sheet):
        return []
    hex_ = parties.hex_of(store, hero_id)
    if hex_ and sheet["training"].get("hex") and list(hex_) != list(sheet["training"]["hex"]):
        trn.stop(sheet, "You've moved on.")
        events = [{"type": "stopped", "reason": "You've moved on.", "made": sheet["training"]["made"], "xp": round(sheet["training"]["xp"])}]
    else:
        events = trn.advance(store, sheet, now, rng)
    save(store, sheet)
    if not events:
        return events
    with adventures.playing(parties.adventure_of(store, hero_id)):
        play = store.get_meta("play") or {}
        turn = play.get("turn", 0)
        for e in events:
            if e["type"] == "level":
                store.add_message("skill", f"{sheet['name']} reaches {e['name']} level {e['level']}.", {**e, "hero": hero_id}, turn)
            elif e["type"] == "caught":
                town = shop.settlement_here(store)
                if town:
                    day = int((store.get_meta("clock") or {}).get("day", 1))
                    rep_.apply_changes(store, [SimpleNamespace(who=town["name"], change=-1, reason="caught thieving")], day)
            elif e["type"] == "stopped":
                _stop_line(store, sheet, e, turn)
    return events


def _stop_line(store: Any, sheet: dict[str, Any], e: dict[str, Any], turn: int) -> None:
    t = sheet["training"]
    made = f" {t['made']} × {t['product']}," if t["made"] and t["skill"] not in ("agility", "thieving") else ""
    coins = f" {t['gold']} gold," if t.get("gold") else ""
    if t.get("lost"):
        made += f" {t['lost']} burnt,"
    store.add_message(
        "skill",
        f"{sheet['name']}: {t['label']}.{made}{coins} {round(t['xp'])} XP. {e['reason']}",
        {**e, "hero": sheet["id"], "skill": t["skill"]},
        turn,
    )


def _tell_stop(store: Any, sheet: dict[str, Any]) -> None:
    """The summary line for training that stopped outside ``settle`` (the player came back)."""
    from app.play import adventures, parties

    t = sheet["training"]
    e = {"type": "stopped", "reason": t["reason"], "made": t["made"], "xp": round(t["xp"])}
    with adventures.playing(parties.adventure_of(store, sheet["id"])):
        _stop_line(store, sheet, e, (store.get_meta("play") or {}).get("turn", 0))


def stop_all(store: Any, hero_ids: list[str], reason: str) -> None:
    """Stop training for these heroes (they set off, or a fight broke out)."""
    for hero_id in hero_ids:
        settle(store, hero_id)
        sheet = store.get_character(hero_id)
        if sheet and trn.stop(sheet, reason):
            save(store, sheet)


def tick_world(store: Any, online_accounts: set[str], host_id: str, now: float | None = None, rng: random.Random | None = None) -> dict[str, list[dict[str, Any]]]:
    """For the ticker: settle every hero training in this world. A hero whose player has
    left stops where they were, unless they asked to keep going while away (then at half
    speed, see ``training.go_away``). Returns events by hero."""
    now = now or time.time()
    out: dict[str, list[dict[str, Any]]] = {}
    for hero in store.list_characters(owner="player"):
        if not trn.active(hero):
            continue
        if (hero.get("account_id") or host_id) not in online_accounts:
            if not trn.go_away(hero, now):
                save(store, hero)
                out[hero["id"]] = [{"type": "stopped", "reason": "left"}]
                continue
            save(store, hero)
        elif (hero.get("training") or {}).get("offline"):
            events = settle(store, hero["id"], now, rng)  # what's due at the away pace first
            hero = store.get_character(hero["id"]) or hero
            if trn.come_back(hero):
                save(store, hero)
                _tell_stop(store, hero)
                events = [*events, {"type": "stopped", "reason": "back"}]
            out[hero["id"]] = events or [{"type": "tick"}]
            continue
        events = settle(store, hero["id"], now, rng)
        out[hero["id"]] = events or [{"type": "tick"}]
    return out
