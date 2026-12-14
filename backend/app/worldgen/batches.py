"""Long lists, made a few at a time.

A world of 60 settlements can't come back in one reply: a small local model runs out of room,
and one that thinks first runs out sooner. So every long list is asked for in batches
(``scale.PER_CALL`` at a time), each batch shown the names already used so it makes new
ones, and a short reply is simply followed by another call, up to a few spare ones
(``scale.TOP_UPS``). Whatever is still missing after that shows in the census.

Each batch is saved as it lands (``part:<key>``), so a stopped run picks up where it was;
the finished list is cached as ``gen:<key>`` like any other step.
"""

from __future__ import annotations

import difflib
import logging
import re
from typing import Any, Awaitable, Callable, Iterable

from app.llm.structured import StructuredOutputError
from app.storage.world_store import WorldStore
from app.worldgen import scale

log = logging.getLogger(__name__)

# The task for one batch: how many to make, and what the list holds so far.
TaskFn = Callable[[int, list[dict[str, Any]]], str]
# One model call for a task, returning the reply as a dict.
AskFn = Callable[[str], Awaitable[dict[str, Any]]]

CLOSE = 0.92  # two names this alike count as the same (for names of 5+ letters)


def norm(name: str) -> str:
    name = re.sub(r"^(the|a|an)\s+", "", str(name or "").strip().lower())
    return re.sub(r"[^a-z0-9 ]+", "", name).strip()


class Names:
    """Names already used, to keep new ones apart from them. Names from the same list are
    kept apart from near-misses too ("Silverfall" and "Silverfal"); names from elsewhere in
    the world (``exact``) only from the same name, so a town may still echo its region."""

    def __init__(self, names: Iterable[str] = (), exact: Iterable[str] = ()):
        self._keys: list[str] = []
        self._exact: set[str] = set()
        self._shown: list[str] = []
        for n in exact:
            key = norm(n)
            if key:
                self._exact.add(key)
        for n in names:
            self.add(n)

    def __len__(self) -> int:
        return len(self._keys)

    @property
    def shown(self) -> list[str]:
        return list(self._shown)

    def clash(self, name: str) -> bool:
        key = norm(name)
        if not key:
            return True
        if key in self._keys or key in self._exact:
            return True
        if len(key) < 5:
            return False
        return bool(difflib.get_close_matches(key, self._keys, n=1, cutoff=CLOSE))

    def add(self, name: str) -> None:
        key = norm(name)
        if key and key not in self._keys:
            self._keys.append(key)
            self._shown.append(" ".join(str(name).split()))


def avoid(names: list[str], limit: int = 120) -> str:
    """A line telling the model which names are taken (the latest ``limit`` of them)."""
    if not names:
        return ""
    shown = names[-limit:]
    return "\nThese names are already used in this world; every new one must be different: " + ", ".join(shown) + "."


ENOUGH = 0.5  # a list at least this full survives batches the model can't answer
GIVE_UP = 2  # failed tries in a row before a list (or one item of an ordered one) goes on without


async def make_list(
    store: WorldStore,
    key: str,
    list_key: str,
    total: int,
    task: TaskFn,
    ask: AskFn,
    *,
    kind: str | None = None,
    taken: Iterable[str] = (),
    budget: int | None = None,
) -> dict[str, Any] | None:
    """``total`` entries of ``list_key``, asked for in batches. ``kind`` picks the batch
    size from ``scale.PER_CALL`` (default: ``list_key``); ``taken`` are names from elsewhere
    in the world that new entries must not repeat. With ``budget``, make at most that many
    calls now and return None if the list isn't finished yet (the background builder does
    one call at a time); the calls made so far are counted in ``part:<key>:calls``."""
    cached = store.get_meta(f"gen:{key}")
    if cached is not None:
        return cached
    kind = kind or list_key
    per = scale.PER_CALL.get(kind, 6)
    items: list[dict[str, Any]] = list(store.get_meta(f"part:{key}") or [])
    used = Names(exact=taken)
    for it in items:
        used.add(it.get("name", ""))
    calls = int(store.get_meta(f"part:{key}:calls") or 0)
    limit = scale.calls_for(kind, total)
    made_now = 0
    failed = 0
    while len(items) < total and calls < limit:
        if budget is not None and made_now >= budget:
            store.set_meta(f"part:{key}:calls", calls)
            return None
        n = min(per, total - len(items))
        try:
            reply = await ask(task(n, items))
            failed = 0
        except StructuredOutputError:
            failed += 1
            calls += 1
            made_now += 1
            if failed < GIVE_UP and calls < limit:
                log.warning("%s: a batch failed; asking again (%d of %d made)", key, len(items), total)
                continue
            if len(items) < ENOUGH * total:
                raise  # too few to go on with; what's made is kept for a resume
            log.warning("%s: batches failed; going on with %d of %d", key, len(items), total)
            break
        calls += 1
        made_now += 1
        for it in reply.get(list_key) or []:
            if len(items) >= total:
                break
            if not isinstance(it, dict) or used.clash(it.get("name", "")):
                continue
            used.add(it["name"])
            items.append(it)
        store.set_meta(f"part:{key}", items)
    if not items:
        raise RuntimeError(f"The model made no {list_key}")
    data = {list_key: items}
    store.set_meta(f"gen:{key}", data)
    store.set_meta(f"part:{key}", None)
    store.set_meta(f"part:{key}:calls", None)
    return data


async def in_order(
    store: WorldStore,
    key: str,
    list_key: str,
    items: list[Any],
    per: int,
    ask: Callable[[list[Any]], Awaitable[dict[str, Any]]],
    budget: int | None = None,
) -> dict[str, Any] | None:
    """One reply entry per item, in order (names for grind spots, bosses, ...), asked for
    ``per`` items at a time. A batch that comes back short keeps the entries it has, and the
    next call asks again from the first one missing: in a real run a reply cut off by
    thinking named 1 boss of 10, and the other 9 were left nameless. An item the model
    skips ``GIVE_UP`` times in a row keeps an empty entry (the code names it). Each batch is
    saved as it lands. With ``budget``, make at most that many calls now and return None if
    not finished."""
    cached = store.get_meta(f"gen:{key}")
    if cached is not None:
        return cached
    out: list[Any] = list(store.get_meta(f"part:{key}") or [])
    misses = int(store.get_meta(f"part:{key}:misses") or 0)
    made_now = 0
    while len(out) < len(items):
        if budget is not None and made_now >= budget:
            return None
        made_now += 1
        chunk = items[len(out) : len(out) + per]
        reply = (await ask(chunk)).get(list_key) or []
        good: list[dict[str, Any]] = []
        for x in reply[: len(chunk)]:  # the entries in order, up to the first unusable one
            if not isinstance(x, dict) or not str(x.get("name") or "").strip():
                break
            good.append(x)
        if good:
            out += good
            misses = 0
        else:
            misses += 1
            if misses >= GIVE_UP:
                out.append({})
                misses = 0
        store.set_meta(f"part:{key}", out)
        store.set_meta(f"part:{key}:misses", misses)
    data = {list_key: out}
    store.set_meta(f"gen:{key}", data)
    store.set_meta(f"part:{key}", None)
    store.set_meta(f"part:{key}:misses", None)
    return data
