import { AsciiArt } from "./Art";
import { useEffect, useState } from "react";
import { api, type DeckAction, type DeckInfo, type GameCard } from "../api";

const TYPE_LABEL: Record<GameCard["type"], string> = {
  attack: "Attack",
  guard: "Guard",
  spell: "Spell",
  technique: "Technique",
  gambit: "Gambit",
  junk: "Junk",
};

/** Change the deck between fights: pick cards in town or at camp, a free camp upgrade a day,
 *  and a trainer's upgrades and removals for gold. */
/** Gold for letting go of a learned card, by rarity (as the server pays). */
const CARD_GOLD: Record<string, number> = { common: 5, uncommon: 15, rare: 50, epic: 150, legendary: 400, unique: 800 };

export function DeckBuilder({ worldId, onClose, onChanged }: { worldId: string; onClose: () => void; onChanged: () => void }) {
  const [info, setInfo] = useState<DeckInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.playDeck(worldId).then(setInfo).catch((e) => setError(e.message));
  }, [worldId]);

  const act = async (action: DeckAction, opts: { card_id?: string; left_out?: string[] }) => {
    setBusy(true);
    setError(null);
    try {
      setInfo(await api.changeDeck(worldId, action, opts));
      if (action !== "choose") onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (!info)
    return <div className="gear-view">{error ? <div className="error">{error}</div> : <p className="muted">Laying out your cards…</p>}</div>;

  const w = info.where;
  const leftOut = info.cards.filter((c) => c.active === false).map((c) => c.id);
  const toggle = (id: string, active: boolean) => act("choose", { left_out: active ? [...leftOut, id] : leftOut.filter((x) => x !== id) });

  return (
    <div className="gear-view deck-builder">
      <header className="gear-head">
        <div>
          <h2>
            Your deck <span className="card-power small" title="The average strength of your active deck; a new hero is about 100">· card power {info.card_power}</span>
          </h2>
          <p className="muted">
            {info.active} of {info.cards.length} cards in the deck (it holds {info.min} to {info.max}). Each turn: draw {info.hand},{" "}
            {info.actions} Actions.
            {info.style === "classic" && " This world uses classic fights; switch to card fights in Edit > World settings."}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      <p className="deck-where">
        {w.edit ? (
          <>
            {w.camp ? "You're at camp" : `You're in ${w.town}`}: you can choose which cards to carry.
            {w.camp && (info.camp_upgrade_left ? " One card can be upgraded for free today." : " Today's free camp upgrade is used.")}
            {w.trainer && ` The craft guild's trainer upgrades a card for ${info.prices.upgrade} gold or helps you drop one for ${info.prices.remove} gold.`}
          </>
        ) : (
          w.why
        )}{" "}
        <span className="muted">You have {info.gold} gold.</span>
      </p>
      {info.passives.length > 0 && (
        <ul className="passive-list small" aria-label="Passives from your gear">
          {info.passives.map((p, i) => (
            <li key={i}>
              <strong>{p.source}:</strong> {p.text}
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">
        New cards come with new gear, and from technique scrolls that foes drop: learn one from your pack and its card joins
        your collection for good.
      </p>
      <ul className="card-grid deck-builder-grid">
        {info.cards.map((c) => (
          <li key={c.id} className="deck-slot">
            <div className={`game-card type-${c.type}${c.rarity ? ` rarity-${c.rarity}` : ""}${c.active === false ? " left-out" : ""}`}>
              <span className="card-cost" title={`${c.cost} Action${c.cost === 1 ? "" : "s"}`}>
                {c.cost}
              </span>
              <span className="card-name">{c.name}</span>
                  <AsciiArt rows={c.art} />
              <span className="card-type">
                {TYPE_LABEL[c.type]}
                {c.tier ? ` · tier ${c.tier}` : ""}
              </span>
              <span className="card-text">{c.text}</span>
            </div>
            <div className="deck-slot-actions">
              {w.edit && (
                <label className="check-row small">
                  <input
                    type="checkbox"
                    checked={c.active !== false}
                    disabled={busy || (c.active !== false && info.active <= info.min)}
                    title={c.active !== false && info.active <= info.min ? `A deck needs at least ${info.min} cards` : undefined}
                    onChange={(e) => toggle(c.id, !e.target.checked)} />
                  <span>In the deck</span>
                </label>
              )}
              {w.camp && info.camp_upgrade_left && !c.upgraded && c.type !== "junk" && (
                <button className="btn small" disabled={busy} onClick={() => act("camp", { card_id: c.id })}>
                  Upgrade free
                </button>
              )}
              {w.trainer && !c.upgraded && c.type !== "junk" && (
                <button className="btn small" disabled={busy || info.gold < info.prices.upgrade} onClick={() => act("upgrade", { card_id: c.id })}>
                  Upgrade ({info.prices.upgrade}g)
                </button>
              )}
              {w.trainer && (
                <button
                  className="btn small"
                  disabled={busy || info.gold < info.prices.remove || info.cards.length <= info.min}
                  title="Gone for good, even with the same gear"
                  onClick={() => act("remove", { card_id: c.id })}
                >
                  Drop ({info.prices.remove}g)
                </button>
              )}
              {c.id.startsWith("earned:") && (
                <button
                  className="btn small btn-quiet"
                  disabled={busy || (c.active !== false && info.active <= info.min)}
                  title="Let go of a card you learned from a scroll"
                  onClick={() => {
                    if (window.confirm(`Let ${c.name} go for ${CARD_GOLD[c.rarity ?? "common"]} gold? It's gone for good.`)) act("salvage", { card_id: c.id });
                  }}
                >
                  Salvage ({CARD_GOLD[c.rarity ?? "common"]}g)
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
