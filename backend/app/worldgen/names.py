"""A name generator: the model gives each people a few sample names, code makes the rest.

Each sample is cut into syllables (a consonant run and its vowels, the last keeping any
trailing consonants); new names join an opening syllable to an ending one, sometimes with
a middle. So a people whose samples are "Thorvak" and "Brenna" gets names like "Thonna"
and "Brevak": in their style, never the same handful twice. Worlds made before sample
names borrow the style of the NPCs already living there.
"""

from __future__ import annotations

import random
import re
from typing import Any, Iterable

VOWELS = "aeiouyàáâäåèéêëìíîïòóôöùúûüæø"
_SYL = re.compile(rf"[^{VOWELS}]*[{VOWELS}]+")
FALLBACK = ["Aldo", "Bren", "Corra", "Davin", "Elsa", "Faro", "Garet", "Hila", "Iven", "Jorra", "Kesta", "Lorn"]


def _word(name: str) -> str:
    """The first word of a name, lower-case letters only ("Old Maren Vell" -> "maren")."""
    words = [re.sub(rf"[^a-z{VOWELS}]", "", w.lower()) for w in re.split(r"[\s\-]+", name)]
    words = [w for w in words if len(w) >= 3 and w not in ("old", "the", "young", "lady", "lord", "sir")]
    return words[0] if words else ""


def syllables(word: str) -> list[str]:
    parts = _SYL.findall(word)
    if not parts:
        return [word] if word else []
    tail = word[len("".join(parts)) :]
    parts[-1] += tail
    return parts


class Namer:
    def __init__(self, samples: Iterable[str]):
        self.starts: list[str] = []
        self.middles: list[str] = []
        self.ends: list[str] = []
        self.samples = [s for s in samples if s.strip()]
        for name in self.samples or FALLBACK:
            parts = syllables(_word(name))
            if len(parts) < 2:
                if parts:
                    self.starts.append(parts[0])
                    self.ends.append(parts[0])
                continue
            self.starts.append(parts[0])
            self.ends.append(parts[-1])
            self.middles.extend(parts[1:-1])

    def one(self, rng: random.Random) -> str:
        start = rng.choice(self.starts)
        middle = rng.choice(self.middles) if self.middles and rng.random() < 0.25 else ""
        end = rng.choice(self.ends)
        if start.endswith(end) or start == end:
            end = rng.choice(self.ends)
        word = start + middle + end
        word = re.sub(rf"([^{VOWELS}])\1\1+", r"\1\1", word)  # no triple letters
        return word[:1].upper() + word[1:]

    def _fresh(self, rng: random.Random, avoid: set[str]) -> str | None:
        for _ in range(30):
            word = self.one(rng)
            if 4 <= len(word) <= 10 and word.lower() not in avoid:
                return word
        return None

    def make(self, rng: random.Random, n: int, used: set[str] | None = None, family: bool = True) -> list[str]:
        """``n`` new names, none in ``used`` (lower-case) or the samples, some with a family name."""
        used = set(used or ()) | {_word(x) for x in self.samples}
        out: list[str] = []
        for _ in range(n * 10):
            if len(out) >= n:
                break
            given = self._fresh(rng, used)
            if not given:
                break
            name = given
            if family and rng.random() < 0.6:
                last = self._fresh(rng, used | {given.lower()})
                if last:
                    name = f"{given} {last}"
            used.update({name.lower(), given.lower()})
            out.append(name)
        return out


def namer_for(store: Any, race: dict[str, Any] | None) -> Namer:
    """A namer for a people: its sample names, else the names of its people already met."""
    samples = list(((race or {}).get("data") or {}).get("sample_names") or [])
    if not samples and race:
        samples = [n["name"] for n in store.list_entities("npc") if n["data"].get("race_id") == race["id"]]
    if not samples:
        samples = [n["name"] for n in store.list_entities("npc")][:12]
    return Namer(samples)


def used_names(store: Any) -> set[str]:
    out: set[str] = set()
    for kind in ("npc", "race", "class", "faction", "settlement", "region", "poi", "deity"):
        for e in store.list_entities(kind):
            out.add(e["name"].lower())
            out.add(e["name"].split()[0].lower())
    return out


def names_by_race(store: Any, rng: random.Random, races: list[dict[str, Any]], each: int) -> dict[str, list[str]]:
    """A few fresh names for each people, for a prompt to pick from."""
    used = used_names(store)
    out = {}
    for race in races:
        made = namer_for(store, race).make(rng, each, used)
        used.update(n.lower() for n in made)
        out[race["name"]] = made
    return out
