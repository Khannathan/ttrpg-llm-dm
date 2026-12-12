// Small helpers shared by the Play screen's parts.
import type { Character } from "../api";

export function signed(n: number) {
  return n >= 0 ? `+${n}` : `${n}`;
}

/** Hurt, or short of something a rest restores (``short``: only what a short rest restores). */
export function worse(c: Character, short = false): boolean {
  const r = c.resources;
  if (c.hp < c.max_hp || (r?.pool && r.pool.points < r.pool.max)) return true;
  if (short || !r) return false;
  if (r.points_max !== undefined && (r.points ?? 0) < r.points_max) return true;
  if (r.slots_max && Object.entries(r.slots_max).some(([t, n]) => (r.slots?.[t] ?? 0) < n)) return true;
  return !!r.uses && Object.values(r.uses).some((n) => n < 1);
}
