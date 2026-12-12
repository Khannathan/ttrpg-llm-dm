import { AsciiArt } from "./Art";
import { CardCost } from "../cardCost";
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
      <p className="small">
        Card power <span className="card-power">{deck.card_power}</span>{" "}
        <span className="muted">(the average strength of the deck; a new hero is about 100)</span>
      </p>
      {(deck.lingering ?? []).length > 0 && (
        <ul className="passive-list small">
          {(deck.lingering ?? []).map((l) => (
            <li key={l.name} title={l.text}>
              <strong>{l.name}</strong> (until a {l.until} rest){l.checks ? `: ${l.checks > 0 ? "+" : ""}${l.checks} to checks` : ""}
            </li>
          ))}
        </ul>
      )}
      {deck.passives.length > 0 && (
        <ul className="passive-list small">
          {deck.passives.map((p, i) => (
            <li key={i}>
              <strong>{p.source}:</strong> {p.text}
            </li>
          ))}
        </ul>
      )}
      <ul className="card-grid">
        {deck.cards.map((c) => (
          <li key={c.id} className={`game-card type-${c.type}${c.rarity ? ` rarity-${c.rarity}` : ""}${c.active === false ? " left-out" : ""}`}>
            <CardCost c={c} />
            <span className="card-name">{c.name}</span>
                  <AsciiArt rows={c.art} />
            <span className="card-type">
              {TYPE_LABEL[c.type]}
              {c.tier ? ` · tier ${c.tier}` : ""}
                    {c.align?.length ? ` · ${c.align.join(" ")}` : ""}
            </span>
            <span className="card-text">{c.text}</span>
            {c.flavour && <span className="card-flavour">{c.flavour}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
