"""Card combat stage 5: changing a deck between fights (no new cards yet)."""

import pytest

from app.play.cards import building as bld
from app.play.cards import decks
from tests.test_play import game  # noqa: F401  (fixture)


def _hero():
    from tests.balance import hero

    s = hero("caster", 5)
    decks.record(s)
    return s


def test_upgrades_and_removals_stick_to_the_card():
    s = _hero()
    cards = decks.collection(s)
    first = cards[0]
    up = bld.upgrade(s, first["id"])
    assert up["upgraded"] and up["name"].endswith("+")
    again = {c["id"]: c for c in decks.collection(s)}
    assert again[first["id"]]["upgraded"]
    with pytest.raises(bld.DeckError):
        bld.upgrade(s, first["id"])
    while len(decks.collection(s)) > decks.MIN_DECK:
        bld.remove(s, decks.collection(s)[-1]["id"])
    with pytest.raises(bld.DeckError):
        bld.remove(s, decks.collection(s)[-1]["id"])
    assert len(decks.build_deck(s)) == decks.MIN_DECK


def test_choosing_cards_keeps_the_deck_in_size():
    s = _hero()
    ids = [c["id"] for c in decks.collection(s)]
    spare = len(ids) - decks.MIN_DECK
    if spare > 0:
        bld.set_left_out(s, ids[:spare])
        assert len(decks.build_deck(s)) == decks.MIN_DECK
    with pytest.raises(bld.DeckError):
        bld.set_left_out(s, ids[: spare + 1])


def test_one_free_camp_upgrade_a_day():
    s = _hero()
    a, b = (c["id"] for c in decks.collection(s)[:2])
    bld.camp_upgrade(s, a, 3)
    with pytest.raises(bld.DeckError):
        bld.camp_upgrade(s, b, 3)
    bld.camp_upgrade(s, b, 4)


def test_prices_grow_with_level():
    assert bld.upgrade_price(21) > bld.upgrade_price(5) == bld.upgrade_price(1)  # by rank
    assert bld.remove_price(21) > bld.remove_price(1)


def test_deck_changes_through_the_game(game):
    client, wid, pc, dm = game
    client.patch(f"/api/worlds/{wid}/settings", json={"combat": "cards"})
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    info = client.get(f"/api/worlds/{wid}/play/deck").json()
    assert info["cards"] and "where" in info and info["prices"]["upgrade"] > 0
    assert not info["camp_upgrade_left"]
    first = info["cards"][0]["id"]
    r = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "camp", "card_id": first})
    assert r.status_code == 400
    assert client.post(f"/api/worlds/{wid}/play/rest").status_code == 200
    info = client.get(f"/api/worlds/{wid}/play/deck").json()
    assert info["where"]["camp"] and info["camp_upgrade_left"]
    r = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "camp", "card_id": first})
    assert r.status_code == 200, r.text
    card = next(c for c in r.json()["cards"] if c["id"] == first)
    assert card["upgraded"] and not r.json()["camp_upgrade_left"]
    assert any(m["data"].get("deck") == "camp" for m in client.get(f"/api/worlds/{wid}/play").json()["messages"])
    hero = client.get(f"/api/worlds/{wid}/characters/{pc['id']}").json()
    gold = hero["gold"]
    r = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "upgrade", "card_id": info["cards"][1]["id"]})
    if info["where"]["trainer"] and gold >= info["prices"]["upgrade"]:
        assert r.status_code == 200
    else:
        assert r.status_code == 400


def test_a_trainer_takes_gold(game, monkeypatch):
    from app.play import shop
    from app.skills import jobs

    client, wid, pc, dm = game
    client.patch(f"/api/worlds/{wid}/settings", json={"combat": "cards"})
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    monkeypatch.setattr(shop, "settlement_here", lambda store: {"id": "t", "name": "Brindle", "kind": "city"})
    monkeypatch.setattr(jobs, "has_guild", lambda town: True)
    monkeypatch.setattr(bld, "upgrade_price", lambda level: 5)
    monkeypatch.setattr(bld, "remove_price", lambda level: 10**6)
    info = client.get(f"/api/worlds/{wid}/play/deck").json()
    assert info["where"]["trainer"] and info["where"]["edit"]
    card = info["cards"][0]["id"]
    price = info["prices"]["upgrade"]
    assert info["gold"] >= price
    poor = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "remove", "card_id": card})
    assert poor.status_code == 400 and "gold" in poor.json()["detail"]
    after = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "upgrade", "card_id": card}).json()
    assert after["gold"] == info["gold"] - price
    assert next(c for c in after["cards"] if c["id"] == card)["upgraded"]
