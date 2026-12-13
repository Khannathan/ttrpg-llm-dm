import { AsciiArt } from "./Art";
import { CardCost } from "../cardCost";
import { useEffect, useState } from "react";
import type { CardFighter, CardFightState, CardMoveKind, CompanionOrder, GameCard, GimmickWidget, HandCard } from "../api";
import { ResourceLine } from "./Powers";

const TYPE_LABEL: Record<GameCard["type"], string> = {
  attack: "Attack",
  guard: "Guard",
  spell: "Spell",
  technique: "Technique",
  gambit: "Gambit",
  junk: "Junk",
};

/** Names to show: foes that share a name get a number ("Bandit 2"). */
function labelsOf(fighters: CardFighter[]): Record<string, string> {
  const out: Record<string, string> = {};
  const seen: Record<string, number> = {};
  for (const f of fighters) {
    const twins = fighters.filter((x) => x.side === f.side && x.name === f.name).length;
    seen[f.name + f.side] = (seen[f.name + f.side] ?? 0) + 1;
    out[f.id] = twins > 1 ? `${f.name} ${seen[f.name + f.side]}` : f.name;
  }
  return out;
}

type Move = (move: CardMoveKind, opts?: { uid?: string; target_id?: string | null; index?: number }) => void;

/** A card fight: foes with their intents, the party, and this player's hand. */
export function CardBattle({
  fight,
  busy,
  onMove,
  onOrder,
  onBoard,
}: {
  fight: CardFightState;
  busy: boolean;
  onMove: Move;
  onOrder: (allyId: string, order: CompanionOrder, target?: string) => void;
  /** At sea: board a battered enemy ship (a fight with its crew). */
  onBoard?: (targetId: string) => void;
}) {
  const me = fight.fighters.find((f) => f.id === fight.me) ?? null;
  const foes = fight.fighters.filter((f) => f.side === "foe");
  const party = fight.fighters.filter((f) => f.side === "party");
  const labels = labelsOf(fight.fighters);
  const [aiming, setAiming] = useState<HandCard | null>(null);
  // A new hand (or a played card) drops any half-made aim.
  const handKey = (me?.hand ?? []).map((c) => c.uid).join(",");
  useEffect(() => setAiming(null), [handKey, fight.round]);

  const waiting = !me || !!me.ready || fight.status !== "active";
  const canAct = !busy && !waiting;
  const othersToGo = party.filter((p) => p.controlled === "player" && p.id !== me?.id && !p.ready && !p.out && p.hp > 0);
  const friends = party.filter((p) => p.controlled === "player").length > 1;
  const choosing = party.filter((p) => p.controlled === "player" && !p.ready && !p.out && p.hp > 0);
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
        {fight.naval ? "At sea · " : ""}Round {fight.round}
        {fight.difficulty !== "normal" && <span className="muted small"> · {fight.difficulty}</span>}
      </h2>
      {fight.naval && onBoard && (fight.naval.boardable.length > 0 || fight.naval.kind !== "beast") && (
        <p className="turn-note">
          {fight.naval.boardable.length
            ? fight.naval.boardable.map((id) => (
                <button key={id} className="btn btn-small" disabled={busy || fight.status !== "active"} onClick={() => onBoard(id)}>
                  Board {labels[id]}
                </button>
              ))
            : "Batter an enemy ship to half its hull, and you can board her."}
        </p>
      )}
      <section className="cb-side cb-foes" aria-label="Foes">
        {back.length > 0 && <FoeRow label="Behind the line" foes={back} labels={labels} aiming={aiming} onAim={aimAt} />}
        <FoeRow label={back.length ? "Front line" : ""} foes={front} labels={labels} aiming={aiming} onAim={aimAt} />
      </section>
      <section className="cb-side cb-party" aria-label="Your side">
        <ul className="cb-row">
          {party.map((p) => (
            <li key={p.id}>
              <Tile f={p} labels={labels} mine={p.id === me?.id} target={!!aiming?.targets.includes(p.id)} onAim={aimAt} />
              {p.controlled === "ai" && !p.minion && p.hp > 0 && !p.out && fight.status === "active" && (
                <Orders ally={p} labels={labels} foes={foes.filter((f) => f.hp > 0 && !f.out)} disabled={busy || waiting} onOrder={onOrder} />
              )}
            </li>
          ))}
        </ul>
      </section>
      {friends && fight.status === "active" && (
        <p className={`turn-note${me && !me.ready ? " mine" : ""}`} aria-live="polite">
          {choosing.length ? `Still choosing: ${choosing.map((p) => labels[p.id]).join(", ")}.` : "Everyone is ready."}
          {fight.phase_started && fight.turn_seconds ? <RoundClock since={fight.phase_started} seconds={fight.turn_seconds} /> : null}
        </p>
      )}
      {aiming && (
        <p className="turn-note mine" aria-live="polite">
          Pick who {aiming.name} goes to: click a highlighted foe or friend.{" "}
          <button className="btn small" onClick={() => setAiming(null)}>
            Cancel
          </button>
        </p>
      )}
      {me && fight.status === "active" && me.ready && (
        <p className="turn-note" aria-live="polite">
          {othersToGo.length ? "Turn ended. The foes move once everyone is ready." : "Turn ended. The foes are moving…"}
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
          {me.gimmick && <GimmickBar w={me.gimmick} name={me.gimmick.name} />}
          <ul className="card-grid cb-hand" aria-label="Your hand">
            {(me.hand ?? []).map((c) => (
              <li key={c.uid}>
                <button
                  className={`game-card type-${c.type}${c.rarity ? ` rarity-${c.rarity}` : ""}${c.playable && canAct ? " playable" : ""}${aiming?.uid === c.uid ? " aiming" : ""}`}
                  disabled={!canAct || !c.playable}
                  aria-pressed={aiming?.uid === c.uid}
                  title={c.playable ? undefined : c.why}
                  onClick={() => pick(c)}
                >
                  <CardCost c={c} now={c.cost_now} />
                  <span className="card-name">{c.name}</span>
                  <span className="vf-glyph" aria-hidden="true"/><AsciiArt rows={c.art} />
                  <span className="card-type">
                    {TYPE_LABEL[c.type]}
                    {c.tier ? ` · tier ${c.tier}` : ""}
                    {c.align?.length ? ` · ${c.align.join(" ")}` : ""}
                    {c.upgraded ? " · upgraded" : ""}
                  </span>
                  <span className="card-text">{c.text}</span>
                  {c._foretold && <span className="card-foretold">Foretold: +40%</span>}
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

function FoeRow({
  label,
  foes,
  labels,
  aiming,
  onAim,
}: {
  label: string;
  foes: CardFighter[];
  labels: Record<string, string>;
  aiming: HandCard | null;
  onAim: (id: string) => void;
}) {
  if (!foes.length) return null;
  return (
    <div className="cb-line">
      {label && <h3 className="cb-label">{label}</h3>}
      <ul className="cb-row">
        {foes.map((f) => (
          <li key={f.id}>
            <Tile f={f} labels={labels} target={!!aiming?.targets.includes(f.id)} onAim={onAim} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Tile({
  f,
  labels,
  mine,
  target,
  onAim,
}: {
  f: CardFighter;
  labels: Record<string, string>;
  mine?: boolean;
  target: boolean;
  onAim: (id: string) => void;
}) {
  const down = !!f.out || f.hp <= 0;
  const pct = f.max_hp ? Math.max(0, Math.min(100, (f.hp / f.max_hp) * 100)) : 0;
  const body = (
    <>
      <span className="cb-name">
        {labels[f.id] ?? f.name}
        {mine && <span className="muted small"> (you)</span>}
        {f.threat && f.threat !== "standard" && <span className="cb-threat">{f.threat}</span>}
      </span>
      {f.side === "foe" && <span className={"vf-glyph "+f.threat} aria-hidden="true"/>}
      {f.side === "foe" && <AsciiArt rows={f.art} big={f.threat === "boss"} />}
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
          <span key={s.name} className={`cb-status st-${s.name} st-${s.kind ?? "debuff"}`} title={s.text}>
            {s.name} {s.stacks}
          </span>
        ))}
      </span>
      {f.side === "foe" && !down && f.intent_text && (
        <span className={`cb-intent in-${f.intent?.kind ?? "other"}`} title="What it will do when the foes move">
          {f.intent_text}
          {f.resist && f.resist.chance > 0 && (
            <span className="cb-resist" title={`Your ${f.resist.save} save: ${f.resist.chance}% to shake it off`}>
              {" "}({f.resist.chance}% to resist)
            </span>
          )}
        </span>
      )}
      {f.side === "foe" && !down && !!f.traits?.length && (
        <span className="cb-traits">
          {f.traits.map((t) => (
            <span key={t.id} className="cb-trait" title={t.text}>
              {t.name}
            </span>
          ))}
        </span>
      )}
      {f.side === "foe" && f.shaken && !down && <span className="cb-shaken">wavering</span>}
      {f.side === "party" && f.controlled === "player" && !down && (
        <span className="muted small">{f.ready ? "turn ended" : `${plural(f.actions ?? 0, "Action")} · ${plural(f.hand_size ?? 0, "card")}`}</span>
      )}
      {f.side === "party" && f.controlled === "ai" && !down && (
        <span className="cb-plan" title="What they'll play once you end your turn, if nothing changes">
          {f.plan?.length ? (
            <>
              <span className="muted">Plans: </span>
              {f.plan.map((p) => (p.target ? `${p.card} → ${labels[p.target] ?? "?"}` : p.card)).join(", ")}
            </>
          ) : (
            <span className="muted">{f.order === "hold" ? "Holding back: nothing to guard or heal with" : "Nothing worth playing"}</span>
          )}
        </span>
      )}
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

/** Orders for a companion: its own judgment, only hit one foe, or hold back. */
function Orders({
  ally,
  labels,
  foes,
  disabled,
  onOrder,
}: {
  ally: CardFighter;
  labels: Record<string, string>;
  foes: CardFighter[];
  disabled: boolean;
  onOrder: (allyId: string, order: CompanionOrder, target?: string) => void;
}) {
  const value = ally.order === "focus" && ally.focus_id ? `focus:${ally.focus_id}` : ally.order ?? "free";
  return (
    <label className="cb-orders">
      <span className="muted small">{ally.helper ? "Ask them to" : "Orders"}</span>
      <select
        value={value}
        disabled={disabled}
        onChange={(e) => {
          const v = e.target.value;
          if (v.startsWith("focus:")) onOrder(ally.id, "focus", v.slice(6));
          else onOrder(ally.id, v as CompanionOrder);
        }}
      >
        <option value="free">Use their own judgment</option>
        <option value="hold">Hold back: guard and heal only</option>
        {foes.map((f) => (
          <option key={f.id} value={`focus:${f.id}`}>
            Focus {labels[f.id] ?? f.name}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Seconds left in the round when friends play together; then the game plays for whoever is late. */
function RoundClock({ since, seconds }: { since: number; seconds: number }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(t);
  }, []);
  const left = Math.max(0, Math.round(since + seconds - now));
  return <span className="muted"> {left ? `${left}s left in the round.` : "Time's up: the game plays the rest."}</span>;
}

/** The hero's deck gimmick as it stands this fight: a counter, their thrall, or marks on foes. */
export function GimmickBar({ w, name }: { w: GimmickWidget; name: string }) {
  if (w.kind === "counter")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong>{" "}
        <span className="gimmick-pips" aria-hidden>
          {Array.from({ length: Math.min(w.max, Math.max(w.value, 10)) }, (_, i) => (
            <span key={i} className={`pip${i < w.value ? " full" : ""}`} />
          ))}
        </span>{" "}
        <span>{w.value}</span>
        {w.note && <span className="muted small"> · {w.note}</span>}
      </p>
    );
  if (w.kind === "minion")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong> {w.name}:{" "}
        {w.fallen ? <span className="muted">fallen (reforms next turn)</span> : `${w.hp} / ${w.max_hp} HP`}
        {w.rank > 0 && <span className="muted small"> · Bond rank {w.rank}</span>}
      </p>
    );
  if (w.kind === "toggle")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong>{" "}
        {w.options.map((o) => (
          <span key={o} className={`gimmick-mark${o === w.value ? " ripe" : " muted"}`}>
            {o}
          </span>
        ))}
        {w.note && <span className="muted small"> · {w.note}</span>}
      </p>
    );
  if (w.kind === "meter")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong>{" "}
        <meter className="gimmick-meter" min={0} max={w.max} value={w.value} high={w.mark ?? undefined} aria-label={`${w.value} of ${w.max}`} />{" "}
        <span>
          {w.value}/{w.max}
        </span>
        {w.note && <span className="muted small"> · {w.note}</span>}
      </p>
    );
  if (w.kind === "slots")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong>{" "}
        {w.slots.length ? (
          w.slots.map((sl, i) => (
            <span key={i} className="gimmick-mark" title={sl.text}>
              {sl.name} · {sl.left}
            </span>
          ))
        ) : (
          <span className="muted small">None yet (up to {w.max})</span>
        )}
      </p>
    );
  if (w.kind === "dice")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}</strong>{" "}
        {w.dice.length ? (
          w.dice.map((d, i) => (
            <span key={i} className="gimmick-die" aria-label={`die showing ${d}`}>
              {d}
            </span>
          ))
        ) : (
          <span className="muted small">All spent this turn</span>
        )}
      </p>
    );
  if (w.kind === "peek")
    return (
      <p className="cb-gimmick" aria-label={name}>
        <strong>{w.label}:</strong>{" "}
        {w.cards.map((c, i) => (
          <span key={i} className={`gimmick-mark${c.foretold ? " ripe" : ""}`}>
            {c.name}
            {c.foretold ? " ✦" : ""}
          </span>
        ))}
        {w.foretold_in_hand > 0 && <span className="muted small"> · {w.foretold_in_hand} Foretold in hand (+40%)</span>}
      </p>
    );
  return (
    <p className="cb-gimmick" aria-label={name}>
      <strong>{w.label}</strong>{" "}
      {w.marks.length
        ? w.marks.map((m) => (
            <span key={m.id} className={`gimmick-mark${m.stacks >= m.hp ? " ripe" : ""}`}>
              {m.name} {m.text ?? `${m.stacks}/${m.hp}`}
            </span>
          ))
        : <span className="muted small">No foe is marked yet. A foe whose {w.label} reaches its HP falls as your turn ends.</span>}
    </p>
  );
}
