// Small helpers shared by the Play screen's parts.
import type { Character } from "../api";

export function signed(n: number) {
  return n >= 0 ? `+${n}` : `${n}`;
}

/** Hurt, or short of something a rest restores (``short``: only what a short rest restores). */
export function worse(c: Character, short = false): boolean {
  const r = c.resources;
  if (c.hp < c.max_hp) return true;
  if (short || !r?.uses) return false;
  return Object.entries(r.uses).some(([id, n]) => n < (r.uses_max?.[id] ?? 1));
}
