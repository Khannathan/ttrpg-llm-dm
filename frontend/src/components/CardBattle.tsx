import { useEffect, useState } from "react";
import type { CardFighter, CardFightState, CardMoveKind, GameCard, HandCard } from "../api";
import { ResourceLine } from "./Powers";

const TYPE_LABEL: Record<GameCard["type"], string> = {
  attack: "Attack",
  guard: "Guard",
  spell: "Spell",
  technique: "Technique",
  gambit: "Gambit",
  junk: "Junk",
};

type Move = (move: CardMoveKind, opts?: { uid?: string; target_id?: string | null; index?: number }) => void;

/** A card fight: foes with their intents, the party, and this player's hand. */
export function CardBattle({ fight, busy, onMove }: { fight: CardFightState; busy: boolean; onMove: Move }) {
  const me = fight.fighters.find((f) => f.id === fight.me) ?? null;
  const foes = fight.fighters.filter((f) => f.side === "foe");
  const party = fight.fighters.filter((f) => f.side === "party");
  const [aiming, setAiming] = useState<HandCard | null>(null);
  // A new hand (or a played card) drops any half-made aim.
  const handKey = (me?.hand ?? []).map((c) => c.uid).join(",");
  useEffect(() => setAiming(null), [handKey, fight.round]);

  const waiting = !me || !!me.ready || fight.status !== "active";
  const canAct = !busy && !waiting;
  const othersToGo = party.filter((p) => p.controlled === "player" && p.id !== me?.id && !p.ready && !p.out && p.hp > 0);
  const shaken = fight.shaken || foes.some((f) => f.shaken && !f.out && f.hp > 0);

  const pick = (c: HandCard) => {
    if (!canAct || !c.playable) return;
    if (aiming?.uid === c.uid) return setAiming(null);
    if (c.targets.length > 1) return setAiming(c);
    onMove("play", { uid: c.uid, target_id: c.targets[0] ?? null });
  };
  const aimAt = (id: string) => {
    if (!aiming || !aiming.targets.includes(id)) return;
    onMove("play", { uid: aiming.uid, target_id: id });
    setAiming(null);
  };

  const back = foes.filter((f) => f.row === "back");
  const front = foes.filter((f) => f.row !== "back");
  return (
    <div className="combat-panel card-battle">
      <h2>
        Round {fight.round}
        {fight.difficulty !== "normal" && <span className="muted small"> · {fight.difficulty}</span>}
      </h2>
      <section className="cb-side cb-foes" aria-label="Foes">
        {back.length > 0 && <FoeRow label="Behind the line" foes={back} aiming={aiming} onAim={aimAt} />}
        <FoeRow label={back.length ? "Front line" : ""} foes={front} aiming={aiming} onAim={aimAt} />
      </section>
      <section className="cb-side cb-party" aria-label="Your side">
        <ul className="cb-row">
          {party.map((p) => (
            <li key={p.id}>
              <Tile f={p} mine={p.id === me?.id} target={!!aiming?.targets.includes(p.id)} onAim={aimAt} />
            </li>
          ))}
        </ul>
      </section>
      {aiming && (
        <p className="turn-note mine" aria-live="polite">
          Pick who {aiming.name} goes to.{" "}
          <button className="btn small" onClick={() => setAiming(null)}>
            Cancel
          </button>
        </p>
      )}
      {me && fight.status === "active" && me.ready && (
        <p className="turn-note" aria-live="polite">
          {othersToGo.length
            ? `Turn ended. Waiting for ${othersToGo.map((p) => p.name).join(", ")}…`
            : "Turn ended. The foes are moving…"}
        </p>
      )}
      {me && (
        <>
          <div className="cb-bar">
            <span className="cb-actions" title="Actions left this round; cards cost Actions">
              {Array.from({ length: Math.max(3, me.actions ?? 0) }, (_, i) => (
                <span key={i} className={`pip${i < (me.actions ?? 0) ? " full" : ""}`} />
              ))}
              <span className="small">{plural(me.actions ?? 0, "Action")}</span>
            </span>
            <span className="cb-piles muted small">
              Draw {me.draw_size} · Discard {me.discard_size}
              {me.faded_size ? ` · Faded ${me.faded_size}` : ""}
            </span>
            <span className="cb-buttons">
              <button className="btn btn-primary" disabled={!canAct} onClick={() => onMove("end")} title="Keep your Guard up and let the foes move">
                End turn
              </button>
              {shaken && (
                <button className="btn" disabled={!canAct} onClick={() => onMove("surrender")} title="They're wavering: roll to make them give up">
                  Demand surrender
                </button>
              )}
              <button className="btn" disabled={!canAct} onClick={() => onMove("flee")} title="Roll to break away; harder against more foes">
                Flee
              </button>
            </span>
          </div>
          <ul className="card-grid cb-hand" aria-label="Your hand">
            {(me.hand ?? []).map((c) => (
              <li key={c.uid}>
                <button
                  className={`game-card type-${c.type}${c.playable && canAct ? " playable" : ""}${aiming?.uid === c.uid ? " aiming" : ""}`}
                  disabled={!canAct || !c.playable}
                  aria-pressed={aiming?.uid === c.uid}
                  title={c.playable ? undefined : c.why}
                  onClick={() => pick(c)}
                >
                  <span className="card-cost" title={`${c.cost} Action${c.cost === 1 ? "" : "s"}`}>
                    {c.cost}
                  </span>
                  <span className="card-name">{c.name}</span>
                  <span className="card-type">
                    {TYPE_LABEL[c.type]}
                    {c.tier ? ` · tier ${c.tier}` : ""}
                    {c.upgraded ? " · upgraded" : ""}
                  </span>
                  <span className="card-text">{c.text}</span>
                  {!c.powered && <span className="card-weak">Nothing left to power it: plays weaker</span>}
                  {!c.playable && c.why && <span className="card-why">{c.why}</span>}
                </button>
              </li>
            ))}
          </ul>
          {!!me.belt?.length && (
            <div className="cb-belt" role="group" aria-label="Belt">
              <span className="muted small">Belt (free, once each):</span>
              {me.belt.map((b, i) => (
                <button key={b.item_id + i} className="btn small potion" disabled={!canAct} onClick={() => onMove("belt", { index: i })}>
                  {b.name} <span className="muted">+{b.heal} HP</span>
                </button>
              ))}
            </div>
          )}
          {me.resources && <ResourceLine res={me.resources} />}
        </>
      )}
      <p className="muted small">
        Play cards with your Actions, then end your turn. Each foe shows what it will do next. Guard soaks damage until your next turn;
        Ward lasts the whole fight. Foes behind the line can only be hit by cards with Reach. The game does the numbers; the DM tells the
        story when the fight ends.
      </p>
    </div>
  );
}

function FoeRow({ label, foes, aiming, onAim }: { label: string; foes: CardFighter[]; aiming: HandCard | null; onAim: (id: string) => void }) {
  if (!foes.length) return null;
  return (
    <div className="cb-line">
      {label && <h3 className="cb-label">{label}</h3>}
      <ul className="cb-row">
        {foes.map((f) => (
          <li key={f.id}>
            <Tile f={f} target={!!aiming?.targets.includes(f.id)} onAim={onAim} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Tile({ f, mine, target, onAim }: { f: CardFighter; mine?: boolean; target: boolean; onAim: (id: string) => void }) {
  const down = !!f.out || f.hp <= 0;
  const pct = f.max_hp ? Math.max(0, Math.min(100, (f.hp / f.max_hp) * 100)) : 0;
  const body = (
    <>
      <span className="cb-name">
        {f.name}
        {mine && <span className="muted small"> (you)</span>}
        {f.threat && f.threat !== "standard" && <span className="cb-threat">{f.threat}</span>}
      </span>
      <span className="cb-hp" aria-label={`${f.hp} of ${f.max_hp} HP`}>
        <span className="cb-hp-fill" style={{ width: `${pct}%` }} />
        <span className="cb-hp-text num">{down ? f.out || "down" : `${f.hp}/${f.max_hp}`}</span>
      </span>
      <span className="cb-defense">
        {f.guard > 0 && (
          <span className="cb-guard" title="Guard: soaks damage, gone at the start of its owner's turn">
            Guard {f.guard}
          </span>
        )}
        {f.ward > 0 && (
          <span className="cb-ward" title="Ward: soaks damage for the whole fight">
            Ward {f.ward}
          </span>
        )}
        {f.statuses.map((s) => (
          <span key={s.name} className={`cb-status st-${s.name}`} title={s.text}>
            {s.name} {s.stacks}
          </span>
        ))}
      </span>
      {f.side === "foe" && !down && f.intent_text && (
        <span className={`cb-intent in-${f.intent?.kind ?? "other"}`} title="What it will do when the foes move">
          {f.intent_text}
        </span>
      )}
      {f.side === "foe" && f.shaken && !down && <span className="cb-shaken">wavering</span>}
      {f.side === "party" && f.controlled === "player" && !down && (
        <span className="muted small">{f.ready ? "turn ended" : `${plural(f.actions ?? 0, "Action")} · ${plural(f.hand_size ?? 0, "card")}`}</span>
      )}
      {f.side === "party" && f.controlled === "ai" && !down && <span className="muted small">companion</span>}
    </>
  );
  const cls = `cb-tile ${f.side}${down ? " down" : ""}${mine ? " mine" : ""}${target ? " target" : ""}`;
  return target ? (
    <button className={cls} onClick={() => onAim(f.id)}>
      {body}
    </button>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}
