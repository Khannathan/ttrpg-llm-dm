import { useEffect, useState } from "react";
import { api, type DeckView, type GameCard } from "../api";

const TYPE_LABEL: Record<GameCard["type"], string> = {
  attack: "Attack",
  guard: "Guard",
  spell: "Spell",
  technique: "Technique",
  gambit: "Gambit",
  junk: "Junk",
};

/** The hero's cards for card fights: what their gear, role and abilities give. Read-only for now. */
export function Deck({ worldId, characterId }: { worldId: string; characterId: string }) {
  const [deck, setDeck] = useState<DeckView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.deck(worldId, characterId).then(setDeck).catch((e) => setError(e.message));
  }, [worldId, characterId]);
  if (error) return <p className="error small">{error}</p>;
  if (!deck) return <p className="muted small">Shuffling the deck…</p>;
  return (
    <div className="deck">
      <p className="muted small">
        {deck.active} cards in the deck (it holds {deck.min} to {deck.max}). Each turn: draw {deck.hand}, {deck.actions} Actions.
        Fights at {deck.hp}/{deck.max_hp} HP from the {deck.row} row.
        {deck.belt.length ? ` Belt: ${deck.belt.map((b) => `${b.name} (heals ${b.heal})`).join(", ")}.` : " Belt: empty."}
      </p>
      <ul className="card-grid">
        {deck.cards.map((c) => (
          <li key={c.id} className={`game-card type-${c.type}${c.active === false ? " left-out" : ""}`}>
            <span className="card-cost" title={`${c.cost} Action${c.cost === 1 ? "" : "s"}`}>
              {c.cost}
            </span>
            <span className="card-name">{c.name}</span>
            <span className="card-type">
              {TYPE_LABEL[c.type]}
              {c.tier ? ` · tier ${c.tier}` : ""}
            </span>
            <span className="card-text">{c.text}</span>
            {c.flavour && <span className="card-flavour">{c.flavour}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
