import type { GameCard } from "./api";

/** The cost badge on a card: Actions (X for an X card, the discounted cost when lower),
 * and any HP it costs to play. */
export function CardCost({ c, now }: { c: GameCard; now?: number }) {
  const cost = c.x ? "X" : String(now ?? c.cost);
  const title = c.x
    ? "Spends every Action you have left (X)"
    : `${now ?? c.cost} Action${(now ?? c.cost) === 1 ? "" : "s"}${now !== undefined && now < c.cost ? ` (down from ${c.cost})` : ""}`;
  return (
    <>
      <span className={`card-cost${now !== undefined && now < c.cost ? " discounted" : ""}`} title={title}>
        {cost}
      </span>
      {!!c.hp_cost && (
        <span className="card-hp-cost" title={`Costs ${c.hp_cost} HP to play`}>
          {c.hp_cost} HP
        </span>
      )}
    </>
  );
}
