"""The gimmick balance sweep (stage 8): every deck gimmick, on the role it suits first, fights a
lone boss carrying each foe trait in turn (and none), at ranks 1, 5 and 10 (hero levels 1, 21
and 46), and ordinary fights and bosses in parties of 1-4. Thrall and Tribute fight with their
growth at its level's cap. Results are compared with a plain hero of the same role.

Run from backend/:  python -m tests.gimmick_balance [fights per cell] [only,these,gimmicks]
Findings: docs/gimmick-balance.md.
"""

from __future__ import annotations

import collections
import multiprocessing as mp
import sys
from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards import traits as tr
from app.rules import sim

GROWTH = {"thrall": {"points": 99999}, "tribute": {"embers": 99999}}  # capped by level
RANKS = (1, 5, 10)
TRAITS = ["-", *sorted(tr.TRAITS)]


def _boss(trait: str) -> list[list[dict[str, Any]]]:
    return [[{"name": "Wyrm", "threat": "boss", "attack_name": "claws", "traits": [] if trait == "-" else [trait]}]]


def _cell(args: tuple[str, str, int, str, int]) -> tuple[tuple[str, str, int, str, int], float]:
    gid, role, rank, trait, n = args
    r = sim.fights(role, rank, n=n, gimmick=gid, growth=GROWTH.get(gid), encounters=_boss(trait), seed=11)
    return args, r["win"]


def sweep(n: int = 8, only: list[str] | None = None) -> dict[str, Any]:
    """Solo boss win rate per gimmick and rank (over every trait), the plain role's, and per trait."""
    gids = only or sorted(gm.REGISTRY)
    jobs = [(gid, role, rank, t, n) for gid in [*gids, "none"]
            for role in ([gm.get(gid).roles[0]] if gid != "none" else list(sim.ROLES))
            for rank in RANKS for t in TRAITS]  # fmt: skip
    with mp.Pool() as pool:
        out = pool.map(_cell, jobs, chunksize=4)
    cell: dict[tuple[str, str, int], list[float]] = collections.defaultdict(list)
    by_trait: dict[tuple[str, int], list[float]] = collections.defaultdict(list)
    for (gid, role, rank, t, _), w in out:
        cell[(gid, role, rank)].append(w)
        by_trait[(t, rank)].append(w)
    mean = {k: sum(v) / len(v) for k, v in cell.items()}
    return {
        "plain": {(k[1], k[2]): v for k, v in mean.items() if k[0] == "none"},
        "gimmicks": {k: v for k, v in mean.items() if k[0] != "none"},
        "traits": {k: sum(v) / len(v) for k, v in by_trait.items()},
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    only = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    res = sweep(n, only)
    print("| Gimmick | Role | Rank 1 | Rank 5 | Rank 10 |\n|---|---|---|---|---|")
    rows: dict[tuple[str, str], dict[int, float]] = collections.defaultdict(dict)
    for (gid, role, rank), w in res["gimmicks"].items():
        rows[(gid, role)][rank] = w
    for (gid, role), by in sorted(rows.items()):
        cells = [f"{by[r]:.2f} ({by[r] - res['plain'][(role, r)]:+.2f})" for r in RANKS]
        print(f"| {gm.get(gid).name} | {role} | " + " | ".join(cells) + " |")
    print("\n| Trait | Rank 1 | Rank 5 | Rank 10 |\n|---|---|---|---|")
    for t in TRAITS:
        name = "no trait" if t == "-" else tr.TRAITS[t]["name"]
        print(f"| {name} | " + " | ".join(f"{res['traits'][(t, r)]:.2f}" for r in RANKS) + " |")


if __name__ == "__main__":
    main()
