"""The frame every picture fits: 20 x 8 characters (28 x 12 for bosses), plain ASCII.

``clean`` takes what the model sent and either returns rows that fit exactly or None when
the drawing can't be saved: too empty, too wide to crop without losing it, or not a picture.
"""

from __future__ import annotations

import re
from typing import Any

SIZE = (20, 8)
BOSS_SIZE = (28, 12)
OK_CHARS = {chr(c) for c in range(32, 127)}
MIN_INK = 0.05  # at least this share of the frame drawn
MAX_INK = 0.8  # a solid block isn't a picture
TOO_WIDE = 1.3  # wider than this (after trimming) can't be cropped without losing it


def size_for(kind: str) -> tuple[int, int]:
    return BOSS_SIZE if kind == "boss" else SIZE


def _rows(raw: Any) -> list[str]:
    if isinstance(raw, list):
        text = "\n".join(str(r) for r in raw)
    else:
        text = str(raw or "")
    text = text.replace("\t", "    ").replace("\r", "")
    text = re.sub(r"^```[a-z]*\n?|```\s*$", "", text.strip("\n"), flags=re.M)
    return text.split("\n")


def clean(raw: Any, width: int = SIZE[0], height: int = SIZE[1]) -> list[str] | None:
    """Rows that fit the frame exactly, or None if this isn't a usable drawing."""
    rows = [r.rstrip() for r in _rows(raw)]
    while rows and not rows[0].strip():
        rows.pop(0)
    while rows and not rows[-1].strip():
        rows.pop()
    if not rows or len(rows) > height * 1.5:
        return None
    if any(set(r) - OK_CHARS for r in rows):
        rows = ["".join(ch if ch in OK_CHARS else " " for ch in r).rstrip() for r in rows]
    # Shift the whole picture left by its common margin, then check its width.
    margin = min((len(r) - len(r.lstrip(" ")) for r in rows if r.strip()), default=0)
    rows = [r[margin:] for r in rows]
    widest = max(len(r) for r in rows)
    if widest > width * TOO_WIDE:
        return None
    if _looks_like_text(rows):
        return None
    rows = rows[:height]
    rows = [r[:width] for r in rows]
    # Centre it in the frame.
    widest = max(len(r) for r in rows)
    left = (width - widest) // 2
    top = (height - len(rows)) // 2
    framed = [" " * width] * top + [(" " * left + r).ljust(width) for r in rows]
    framed += [" " * width] * (height - len(framed))
    ink = sum(ch != " " for r in framed for ch in r) / (width * height)
    if not MIN_INK <= ink <= MAX_INK:
        return None
    return framed


def _looks_like_text(rows: list[str]) -> bool:
    """Sentences, not a drawing: mostly letters in runs of words."""
    body = " ".join(rows)
    words = re.findall(r"[A-Za-z]{3,}", body)
    letters = sum(ch.isalpha() for ch in body)
    marks = sum(not ch.isalnum() and ch != " " for ch in body)
    return len(words) >= 4 and letters > 2 * marks
