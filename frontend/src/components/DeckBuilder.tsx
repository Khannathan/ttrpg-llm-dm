import { AsciiArt } from "./Art";
import { CardCost } from "../cardCost";
import { useEffect, useState } from "react";
import { api, type CardLibrary, type DeckAction, type DeckInfo, type GameCard, type GimmickInfo } from "../api";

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
        {!!info.free_upgrades && (
          <strong>
            {" "}
            {info.free_upgrades} free upgrade{info.free_upgrades > 1 ? "s" : ""} from your levels: use them on any card.
          </strong>
        )}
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
      <Library worldId={worldId} />
      <RewardsPanel worldId={worldId} info={info} busy={busy} act={act} onKept={(d) => { setInfo(d); onChanged(); }} />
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
                    {c.align?.length ? ` · ${c.align.join(" ")}` : ""}
              </span>
              <span className="card-text">{c.text}</span>
            </div>
            <div className="deck-slot-actions">
              {w.edit && (
                <label className="check-row small">
                  <input
                    type="checkbox"
                    checked={c.active !== false}
                    disabled={busy || (c.active !== false && info.active <= info.min) || (c.active === false && info.active >= info.max)}
                    title={
                      c.active !== false && info.active <= info.min
                        ? `A deck needs at least ${info.min} cards`
                        : c.active === false && info.active >= info.max
                          ? `Your deck is full (${info.max}): swap this card in for another`
                          : undefined
                    }
                    onChange={(e) => toggle(c.id, !e.target.checked)} />
                  <span>In the deck</span>
                </label>
              )}
              {!!info.free_upgrades && !c.upgraded && c.type !== "junk" && (
                <button className="btn small" disabled={busy} onClick={() => act("level_upgrade", { card_id: c.id })}>
                  Upgrade (level)
                </button>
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
/** Every card this hero can be offered, opened on request. */
function Library({ worldId }: { worldId: string }) {
  const [lib, setLib] = useState<CardLibrary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [group, setGroup] = useState<"gimmick" | "neutral">("gimmick");
  return (
    <details
      className="card-library"
      onToggle={(e) => {
        if ((e.target as HTMLDetailsElement).open && !lib) api.cardLibrary(worldId).then(setLib).catch((x) => setErr(x.message));
      }}
    >
      <summary>Card library: every card you can be offered</summary>
      {err && <div className="error">{err}</div>}
      {lib && (
        <>
          <div className="seg small" role="group" aria-label="Which cards">
            {lib.gimmick && (
              <button className={`btn small${group === "gimmick" ? " active" : ""}`} aria-pressed={group === "gimmick"} onClick={() => setGroup("gimmick")}>
                {lib.gimmick} cards
              </button>
            )}
            <button className={`btn small${group === "neutral" ? " active" : ""}`} aria-pressed={group === "neutral"} onClick={() => setGroup("neutral")}>
              Anyone's cards
            </button>
          </div>
          <table className="library-table small">
            <thead>
              <tr>
                <th scope="col">Card</th>
                <th scope="col">Cost</th>
                <th scope="col">Rarity</th>
                <th scope="col">What it does</th>
              </tr>
            </thead>
            <tbody>
              {lib.cards
                .filter((c) => (c.group === "class" ? "gimmick" : c.group) === (lib.gimmick ? group : "neutral"))
                .map((c) => (
                  <tr key={c.key} className={c.owned ? "owned" : undefined}>
                    <th scope="row">
                      {c.name}
                      {c.owned && <span className="muted"> (yours)</span>}
                      {c.group === "class" && <div className="muted">your class's own</div>}
                      {c.lane && <div className="muted">{c.lane}{c.class_lane ? " · your class" : ""}</div>}
                    </th>
                    <td>{c.cost}</td>
                    <td className={`rarity-text-${c.rarity}`}>{c.rarity}</td>
                    <td>{c.text}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </>
      )}
    </details>
  );
}

/** Cards to choose (one of three), a trainer's lesson, a card of your own every 5 levels, and swaps into a full deck. */
function RewardsPanel({
  worldId,
  info,
  busy,
  act,
  onKept,
}: {
  worldId: string;
  info: DeckInfo;
  busy: boolean;
  act: (action: DeckAction, opts: { card_id?: string; left_out?: string[] }) => void;
  onKept: (d: DeckInfo) => void;
}) {
  const r = info.rewards;
  const [prompt, setPrompt] = useState("");
  const [draft, setDraft] = useState<GameCard | null>(null);
  const [making, setMaking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [swapOut, setSwapOut] = useState<Record<string, string>>({});
  if (!r) return null;
  const full = info.active >= info.max;
  const benched = full ? info.cards.filter((c) => c.active === false && c.id.startsWith("earned:")) : [];
  const inDeck = info.cards.filter((c) => c.active !== false);
  const make = async () => {
    setMaking(true);
    setErr(null);
    try {
      setDraft(await api.forgeCard(worldId, prompt));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setMaking(false);
    }
  };
  const keep = async () => {
    setMaking(true);
    setErr(null);
    try {
      onKept(await api.keepForged(worldId));
      setDraft(null);
      setPrompt("");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setMaking(false);
    }
  };
  if (!r.offers.length && !r.forges && !info.where.trainer && !benched.length) return null;
  return (
    <section className="rewards-panel" aria-label="Card rewards">
      {r.offers.map((o) => (
        <div key={o.id} className="reward-offer">
          <h3>Choose a card: a reward from {o.from}</h3>
          <ul className="card-grid">
            {o.cards.map((c, i) => (
              <li key={i}>
                <button
                  className={`game-card type-${c.type}${c.rarity ? ` rarity-${c.rarity}` : ""} pickable`}
                  disabled={busy}
                  onClick={() => act("pick", { card_id: `${o.id}:${i}` })}
                  aria-label={`Take ${c.name}`}
                >
                  <CardCost c={c} />
                  <span className="card-name">{c.name}</span>
                  <span className="card-type">{TYPE_LABEL[c.type]}</span>
                  <span className="card-text">{c.text}</span>
                </button>
              </li>
            ))}
          </ul>
          <button className="btn btn-quiet small" disabled={busy} onClick={() => act("pass", { card_id: o.id })}>
            Take none of them
          </button>
        </div>
      ))}
      {info.where.trainer && (
        <p className="small">
          The trainer can show you three new cards to choose from.{" "}
          <button className="btn small" disabled={busy || info.gold < r.trainer_price} onClick={() => act("train", {})}>
            Train ({r.trainer_price}g)
          </button>
        </p>
      )}
      {r.forges > 0 && (
        <div className="forge">
          <h3>Make a card of your own{r.forges > 1 ? ` (${r.forges} to make)` : ""}</h3>
          <p className="muted small">Every 5 levels you shape a card yourself. Say what you want; ask again as often as you like, then keep the one you like.</p>
          <div className="field">
            <label htmlFor="forge-prompt">What kind of card?</label>
            <input id="forge-prompt" type="text" maxLength={300} value={prompt} placeholder="A shield bash that leaves them reeling" onChange={(e) => setPrompt(e.target.value)} />
          </div>
          <button className="btn" disabled={making || busy || prompt.trim().length < 3} onClick={make}>
            {making ? "Shaping it…" : draft ? "Ask again" : "Make it"}
          </button>
          {draft && (
            <div className="forge-draft">
              <div className={`game-card type-${draft.type} rarity-${draft.rarity ?? "rare"}`}>
                <CardCost c={draft} />
                <span className="card-name">{draft.name}</span>
                <span className="card-type">{TYPE_LABEL[draft.type]}</span>
                <span className="card-text">{draft.text}</span>
              </div>
              <button className="btn btn-primary" disabled={making} onClick={keep}>
                Keep this card
              </button>
            </div>
          )}
          {err && <div className="error">{err}</div>}
        </div>
      )}
      {benched.length > 0 && (
        <div className="swap">
          <h3>Waiting for a place in your full deck</h3>
          <ul className="plain">
            {benched.map((c) => (
              <li key={c.id} className="small">
                <strong>{c.name}</strong>: {c.text}{" "}
                <select aria-label={`Card to swap out for ${c.name}`} value={swapOut[c.id] ?? ""} onChange={(e) => setSwapOut({ ...swapOut, [c.id]: e.target.value })}>
                  <option value="">Swap out…</option>
                  {inDeck.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>{" "}
                <button className="btn small" disabled={busy || !swapOut[c.id]} onClick={() => act("swap", { card_id: c.id, left_out: [swapOut[c.id]] })}>
                  Swap
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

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
