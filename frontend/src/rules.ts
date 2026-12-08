// Client-side previews of the game's character math. The server recomputes everything
// when the character is saved; these only make the creator responsive.
import type { Entity } from "./api";

export const ABILITY_NAMES: Record<string, string> = {
  STR: "Strength",
  DEX: "Dexterity",
  CON: "Constitution",
  INT: "Intelligence",
  WIS: "Wisdom",
  CHA: "Charisma",
};

/** Classes and abilities are written for ten ranks; each rank spans five hero levels. */
export const LEVELS_PER_RANK = 5;
/** The hero level a rank starts at: rank 3 is level 11. */
export const levelOfRank = (rank: number) => LEVELS_PER_RANK * (Math.max(1, rank) - 1) + 1;
/** The rank (1-10) a hero level falls in. */
export const rankOf = (level: number) => Math.floor((Math.max(1, level) - 1) / LEVELS_PER_RANK) + 1;

export const modifier = (score: number) => Math.floor((score - 10) / 2);
export const signed = (n: number) => (n >= 0 ? `+${n}` : `${n}`);

export function raceBonuses(race: Entity | undefined): Record<string, number> {
  const out: Record<string, number> = {};
  const list = (race?.data.ability_bonuses as { ability: string; bonus: number }[] | undefined) ?? [];
  for (const b of list) out[b.ability] = (out[b.ability] ?? 0) + b.bonus;
  return out;
}

export function pointBuySpent(scores: Record<string, number>, costs: Record<string, number>): number {
  return Object.values(scores).reduce((sum, s) => sum + (costs[String(s)] ?? 99), 0);
}

export function finalScores(base: Record<string, number>, race: Entity | undefined): Record<string, number> {
  const bonus = raceBonuses(race);
  return Object.fromEntries(Object.entries(base).map(([a, s]) => [a, Math.max(1, Math.min(20, s + (bonus[a] ?? 0)))]));
}
