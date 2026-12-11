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
import re
from typing import Any, Awaitable, Callable, Iterable

from app.storage.world_store import WorldStore
from app.worldgen import scale

# The task for one batch: how many to make, and what the list holds so far.
TaskFn = Callable[[int, list[dict[str, Any]]], str]
# One model call for a task, returning the reply as a dict.
AskFn = Callable[[str], Awaitable[dict[str, Any]]]

CLOSE = 0.92  # two names this alike count as the same (for names of 5+ letters)


def norm(name: str) -> str:
    name = re.sub(r"^(the|a|an)\s+", "", str(name or "").strip().lower())
    return re.sub(r"[^a-z0-9 ]+", "", name).strip()


class Names:
    """Names already used, to keep new ones apart from them."""

    def __init__(self, names: Iterable[str] = ()):
        self._keys: list[str] = []
        self._shown: list[str] = []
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
        if key in self._keys:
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
) -> dict[str, Any]:
    """``total`` entries of ``list_key``, asked for in batches. ``kind`` picks the batch
    size from ``scale.PER_CALL`` (default: ``list_key``); ``taken`` are names from elsewhere
    in the world that new entries must not repeat."""
    cached = store.get_meta(f"gen:{key}")
    if cached is not None:
        return cached
    kind = kind or list_key
    per = scale.PER_CALL.get(kind, 6)
    items: list[dict[str, Any]] = list(store.get_meta(f"part:{key}") or [])
    used = Names(taken)
    for it in items:
        used.add(it.get("name", ""))
    calls = 0
    limit = scale.calls_for(kind, total)
    while len(items) < total and calls < limit:
        n = min(per, total - len(items))
        reply = await ask(task(n, items))
        calls += 1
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
    return data
