import { AsciiArt } from "./Art";
import { CardCost } from "../cardCost";
import { useEffect, useState } from "react";
import { api, type DeckAction, type DeckInfo, type GameCard, type GimmickInfo } from "../api";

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
      {info.gimmick && <GimmickPanel g={info.gimmick} busy={busy} canSwitch={w.edit} act={act} />}
      <p className="muted small">
        New cards come with new gear, and from technique scrolls that foes drop: learn one from your pack and its card joins
        your collection for good.
      </p>
      <ul className="card-grid deck-builder-grid">
        {info.cards.map((c) => (
          <li key={c.id} className="deck-slot">
            <div className={`game-card type-${c.type}${c.rarity ? ` rarity-${c.rarity}` : ""}${c.active === false ? " left-out" : ""}`}>
              <CardCost c={c} />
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

/** The hero's deck gimmick: what it does, what it has grown into, a rider to choose, and
 *  (out of a fight) a switch to another gimmick. */
function GimmickPanel({
  g,
  busy,
  canSwitch,
  act,
}: {
  g: GimmickInfo;
  busy: boolean;
  canSwitch: boolean;
  act: (action: DeckAction, opts: { card_id?: string }) => void;
}) {
  const gr = g.growth;
  return (
    <section className="gimmick-panel" aria-label="Deck gimmick">
      <h3>{g.id ? `Deck gimmick: ${g.name}` : "No deck gimmick"}</h3>
      {g.blurb && <p className="small">{g.blurb}</p>}
      {g.lanes && Object.keys(g.lanes).length > 0 && (
        <p className="muted small">
          Ways to build it:{" "}
          {Object.entries(g.lanes)
            .map(([k, v]) => (g.class_lanes?.includes(k) ? `${v} (your class)` : v))
            .join(" · ")}
          .
        </p>
      )}
      {g.twist && (
        <p className="small">
          <strong>Your subclass's twist:</strong> {g.twist.text}.
        </p>
      )}
      {gr && (
        <p className="small">
          <strong>
            {gr.label} {gr.rank}
          </strong>{" "}
          (cap {gr.cap} at your level): {gr.text}. {gr.points} {gr.unit ?? "points"}
          {gr.next != null ? `, next rank at ${gr.next}` : ""}.
          {!!gr.riders?.length && <> Riders: {gr.riders.map((r) => r.text).join("; ")}.</>}
        </p>
      )}
      {!!gr?.offer?.length && (
        <div className="gimmick-offer" role="group" aria-label="Choose a rider">
          <span className="small">Choose a rider:</span>
          {gr.offer.map((o) => (
            <button key={o.id} className="btn small" disabled={busy} onClick={() => act("rider", { card_id: o.id })}>
              {o.text}
            </button>
          ))}
        </div>
      )}
      {canSwitch && (
        <label className="small gimmick-switch">
          Play a different gimmick:{" "}
          <select
            value={g.chosen ?? ""}
            disabled={busy}
            onChange={(e) => {
              const v = e.target.value;
              if (window.confirm("Switch gimmick? Your starting gimmick cards change; growth for each gimmick is kept."))
                act("gimmick", { card_id: v });
            }}
          >
            <option value="">Your class's own</option>
            <option value="none">None (plain cards)</option>
            {g.choices.map((c) => (
              <option key={c.id} value={c.id} title={c.blurb}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
      )}
    </section>
  );
}
