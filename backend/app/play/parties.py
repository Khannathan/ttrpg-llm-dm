"""Parties: players' heroes travelling together, with companions, up to four in all.

A party shares one adventure: its leader's. While a hero is in someone else's party their
own adventure waits where they left it; the party's story log, place on the map, fog,
quests and standing are the leader's adventure, and every member sees and acts in it.
Leaving takes the hero back to their own adventure, standing where the party stood, with
everything the party saw added to their map. A hero's sheet (hit points, pack, gold, XP,
level) is always their own, in a party or out of it.

Heroes can only band together when they stand on the same map tile, and only heroes who
share a party share scenes: everyone else on the tile is "here" (shown on the map, and in
the list of people to invite) but has their own DM.
"""

from __future__ import annotations

import time
from typing import Any

from app.play.cards.decks import power_of
from app.storage.world_store import HERO, WorldStore

INVITES = "party_invites"  # invited hero id -> {party, from, at}
MAX_SIZE = 4  # players' heroes and companions together
INVITE_TTL_S = 600


class PartyError(ValueError):
    """Shown to the player as is."""


# ---- reading ------------------------------------------------------------------------


def _all(store: WorldStore) -> dict[str, dict[str, Any]]:
    return store.list_parties()


def party_of(store: WorldStore, hero_id: str) -> dict[str, Any] | None:
    for party in _all(store).values():
        if hero_id in party["members"]:
            return party
    return None


def adventure_of(store: WorldStore, hero_id: str) -> str:
    """Whose adventure a hero is playing in: their party's, or their own."""
    party = party_of(store, hero_id)
    return party["id"] if party else hero_id


def players(store: WorldStore, adventure: str) -> list[str]:
    """The players' heroes in an adventure, leader first."""
    party = _all(store).get(adventure)
    return list(party["members"]) if party else ([adventure] if adventure else [])


def acting_hero(store: WorldStore, adventure: str) -> str:
    """The hero this request acts as: the request's own hero if they're in this adventure."""
    hero = HERO.get()
    return hero if hero and hero in players(store, adventure) else adventure


def _meta(store: WorldStore, key: str, adventure: str) -> Any:
    from app.play.adventures import playing

    with playing(adventure):
        return store.get_meta(key)


def hex_of(store: WorldStore, hero_id: str) -> list[int] | None:
    return (_meta(store, "party", adventure_of(store, hero_id)) or {}).get("hex")


def _started(store: WorldStore, hero_id: str) -> bool:
    return bool(_meta(store, "play", hero_id))


def _companions(store: WorldStore, play: dict[str, Any] | None) -> list[str]:
    out = []
    for cid in (play or {}).get("companions", []):
        c = store.get_character(cid)
        if c and c.get("companion", {}).get("status") == "active":
            out.append(cid)
    return out


def size(store: WorldStore, adventure: str) -> int:
    return len(players(store, adventure)) + len(_companions(store, _meta(store, "play", adventure)))


def room(store: WorldStore, adventure: str) -> int:
    return MAX_SIZE - size(store, adventure)


def companion_room(store: WorldStore, adventure: str) -> int:
    """How many more companions fit: a party is four, players and companions together."""
    return max(0, room(store, adventure))


def invites_for(store: WorldStore, hero_id: str) -> dict[str, Any] | None:
    invite = (store.get_world_meta(INVITES) or {}).get(hero_id)
    if not invite or time.time() - invite.get("at", 0) > INVITE_TTL_S:
        return None
    return invite


def _hero_line(store: WorldStore, hero_id: str, online: set[str], host_id: str) -> dict[str, Any] | None:
    hero = store.get_character(hero_id)
    if not hero:
        return None
    account = hero.get("account_id") or host_id
    return {
        "id": hero_id,
        "name": hero["name"],
        "level": hero.get("level", 1),
        "hp": hero.get("hp"),
        "max_hp": hero.get("max_hp"),
        "account_id": account,
        "online": account in online,
        "class": (hero.get("class") or {}).get("name", ""),
        "race": (hero.get("race") or {}).get("name", ""),
        "card_power": power_of(hero),
    }


def roster(store: WorldStore, hero_id: str, online: set[str], host_id: str) -> dict[str, Any]:
    """The hero's party and who else is around, for the Play page."""
    party = party_of(store, hero_id)
    adventure = party["id"] if party else hero_id
    members = [
        x for x in (_hero_line(store, h, online, host_id) for h in players(store, adventure)) if x
    ]
    here = []
    my_hex = hex_of(store, hero_id)
    for other in everyone(store, online, host_id):
        if other["id"] in players(store, adventure) or other["hex"] != my_hex:
            continue
        here.append(other)
    invite = invites_for(store, hero_id)
    if invite:
        inviter = store.get_character(invite["from"]) or {}
        invite = {**invite, "from_name": inviter.get("name", "Someone")}
    return {
        "id": party["id"] if party else None,
        "me": hero_id,
        "leader": adventure,
        "members": members,
        "here": here,
        "invite": invite,
        "room": room(store, adventure),
        "max_size": MAX_SIZE,
    }


def everyone(store: WorldStore, online: set[str], host_id: str) -> list[dict[str, Any]]:
    """Every hero with an adventure under way: where they stand and whose party they're in."""
    out = []
    for hero in store.list_characters(owner="player"):
        if hero.get("dead") or not _started(store, hero["id"]):
            continue
        line = _hero_line(store, hero["id"], online, host_id)
        if not line:
            continue
        party = party_of(store, hero["id"])
        line["hex"] = hex_of(store, hero["id"])
        line["party"] = party["id"] if party else None
        out.append(line)
    return out


# ---- changing ------------------------------------------------------------------------


def _save(store: WorldStore, parties: dict[str, Any]) -> None:
    store.save_parties(parties)


def _not_fighting(store: WorldStore, adventure: str, who: str) -> None:
    play = _meta(store, "play", adventure) or {}
    if (play.get("vesper") or {}).get("run"):
        raise PartyError("Leave the abbey before changing parties")
    if play.get("mode") == "combat":
        raise PartyError(f"{who} {'are' if who == 'You' else 'is'} in the middle of a fight")
    if play.get("over"):
        raise PartyError(f"{'Your' if who == 'You' else who + chr(39) + 's'} story has ended")


def invite(store: WorldStore, from_hero: str, to_hero: str) -> dict[str, Any]:
    if from_hero == to_hero:
        raise PartyError("You're already with yourself")
    them = store.get_character(to_hero)
    if not them or them.get("owner") != "player" or not _started(store, to_hero):
        raise PartyError("That hero isn't out in the world")
    if party_of(store, to_hero):
        raise PartyError(f"{them['name']} is already in a party")
    if hex_of(store, from_hero) != hex_of(store, to_hero):
        raise PartyError(f"{them['name']} isn't here: you can only band together on the same tile")
    adventure = adventure_of(store, from_hero)
    _not_fighting(store, adventure, "You")
    _not_fighting(store, to_hero, them["name"])
    theirs = len(_companions(store, _meta(store, "play", to_hero)))
    if room(store, adventure) < 1 + theirs:
        raise PartyError(
            f"No room: a party is at most {MAX_SIZE}, companions included"
            + (f", and {them['name']} travels with {theirs}" if theirs else "")
        )
    invites = dict(store.get_world_meta(INVITES) or {})
    invites[to_hero] = {"party": adventure, "from": from_hero, "at": time.time()}
    store.set_world_meta(INVITES, invites)
    return invites[to_hero]


def decline(store: WorldStore, hero_id: str) -> None:
    invites = dict(store.get_world_meta(INVITES) or {})
    invites.pop(hero_id, None)
    store.set_world_meta(INVITES, invites)


def accept(store: WorldStore, hero_id: str) -> dict[str, Any]:
    """Join the party that invited this hero. Their companions come along."""
    from app.play.adventures import playing

    offer = invites_for(store, hero_id)
    if not offer:
        raise PartyError("That invitation has lapsed")
    decline(store, hero_id)
    adventure = adventure_of(store, offer["from"])  # the inviter may have joined someone since
    if party_of(store, hero_id):
        raise PartyError("You're already in a party")
    me = store.get_character(hero_id) or {}
    if hex_of(store, hero_id) != hex_of(store, adventure):
        raise PartyError("The party has moved on: you can only join on the same tile")
    _not_fighting(store, adventure, "The party")
    _not_fighting(store, hero_id, "You")
    mine = _companions(store, _meta(store, "play", hero_id))
    if room(store, adventure) < 1 + len(mine):
        raise PartyError(f"No room left: a party is at most {MAX_SIZE}, companions included")
    parties = _all(store)
    party = parties.get(adventure) or {"id": adventure, "members": [adventure], "brought": {}, "formed": time.time()}
    party["members"] = [*party["members"], hero_id]
    party["brought"] = {**party.get("brought", {}), hero_id: mine}
    parties[adventure] = party
    _save(store, parties)
    with playing(adventure):
        play = store.get_meta("play") or {}
        play["companions"] = [*play.get("companions", []), *mine]
        store.set_meta("play", play)
        names = " and ".join([me.get("name", "Someone"), *[(store.get_character(c) or {}).get("name", "") for c in mine]])
        store.add_message("party", f"{names} join{'s' if not mine else ''} the party.", {"event": "join", "hero": hero_id}, play.get("turn", 0))
    with playing(hero_id):
        mine_play = store.get_meta("play") or {}
        store.add_message("party", "You join a party. Your own story waits here until you leave it.", {"event": "join"}, mine_play.get("turn", 0))
    return party


def leave(store: WorldStore, hero_id: str) -> None:
    """Leave the party. When its leader leaves, everyone goes their own way."""
    party = party_of(store, hero_id)
    if not party:
        raise PartyError("You're not in a party")
    _not_fighting(store, party["id"], "The party")
    if hero_id == party["id"]:
        for member in party["members"][1:]:
            _part(store, party, member, "The party breaks up.")
        parties = _all(store)
        parties.pop(party["id"], None)
        _save(store, parties)
        return
    _part(store, party, hero_id, None)
    parties = _all(store)
    party = parties[party["id"]]
    party["members"] = [m for m in party["members"] if m != hero_id]
    party["brought"].pop(hero_id, None)
    if len(party["members"]) <= 1:
        parties.pop(party["id"], None)
    _save(store, parties)


def _part(store: WorldStore, party: dict[str, Any], hero_id: str, why: str | None) -> None:
    """Send one member back to their own adventure, where the party stands."""
    from app.play.adventures import playing

    adventure = party["id"]
    me = store.get_character(hero_id) or {}
    with playing(adventure):
        play = store.get_meta("play") or {}
        place = store.get_meta("party") or {}
        seen = store.get_meta("revealed") or []
        brought = [c for c in party.get("brought", {}).get(hero_id, []) if c in play.get("companions", [])]
        play["companions"] = [c for c in play.get("companions", []) if c not in brought]
        store.set_meta("play", play)
        store.add_message("party", why or f"{me.get('name', 'Someone')} leaves the party.", {"event": "leave", "hero": hero_id}, play.get("turn", 0))
    with playing(hero_id):
        own = store.get_meta("play") or {}
        own["companions"] = [*[c for c in own.get("companions", []) if c not in brought], *brought]
        own["pending_check"] = None
        store.set_meta("play", own)
        if place.get("hex"):
            store.set_meta("party", {"hex": place["hex"]})
        mine = store.get_meta("revealed") or []
        known = {tuple(h) for h in mine}
        store.set_meta("revealed", [*mine, *[h for h in seen if tuple(h) not in known]])
        store.add_message(
            "party",
            (why + " " if why else "") + "You go your own way from here; your own story picks up where the party stood.",
            {"event": "leave"},
            own.get("turn", 0),
        )


def forget(store: WorldStore, hero_id: str) -> None:
    """A deleted hero leaves any party (a deleted leader breaks it up)."""
    party = party_of(store, hero_id)
    parties = _all(store)
    if party:
        if hero_id == party["id"]:
            for member in party["members"][1:]:
                try:
                    _part(store, party, member, "The party breaks up.")
                except Exception:  # noqa: BLE001 - a broken member mustn't block the delete
                    pass
            parties.pop(party["id"], None)
        else:
            party["members"] = [m for m in party["members"] if m != hero_id]
            party.get("brought", {}).pop(hero_id, None)
            if len(party["members"]) <= 1:
                parties.pop(party["id"], None)
            else:
                parties[party["id"]] = party
        _save(store, parties)
    decline(store, hero_id)
