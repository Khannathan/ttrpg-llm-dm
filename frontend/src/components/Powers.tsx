// Spells and abilities: the list on the sheet, what's left to spend, and using them
// while exploring. The game works out every number; these only show and send choices.
import { useState } from "react";
import { api, type Character, type PlayState, type Power, type Resources } from "../api";
import { levelOfRank } from "../rules";

const TIER = ["at will", "1st", "2nd", "3rd", "4th", "5th"];

/** What's left to spend, e.g. "1st ●●○ · 2nd ●○", "Spell points 5 of 9" or "Grit ●●●○". */
export function ResourceLine({ res }: { res?: Resources }) {
  if (!res) return null;
  let spells = null;
  if (res.slots && res.slots_max) {
    spells = (
      <span className="resource-line" aria-label="Spell slots left">
        {Object.entries(res.slots_max).map(([t, max]) => {
          const left = res.slots?.[t] ?? 0;
          return (
            <span key={t} className="slot-tier" title={`${left} of ${max} ${TIER[Number(t)]}-tier slots left`}>
              <span className="slot-label">{TIER[Number(t)]}</span>
              {Array.from({ length: max }, (_, i) => (
                <span key={i} className={`pip${i < left ? " full" : ""}`} aria-hidden="true" />
              ))}
            </span>
          );
        })}
      </span>
    );
  } else if (res.points_max !== undefined) {
    spells = (
      <span className="resource-line num">
        Spell points {res.points ?? 0} of {res.points_max}
      </span>
    );
  }
  const pool = res.pool ? <PoolLine pool={res.pool} /> : null;
  if (!spells && !pool) return null;
  return (
    <>
      {spells}
      {pool}
    </>
  );
}

/** The technique pool as pips, refilled by a short or long rest. */
export function PoolLine({ pool }: { pool: NonNullable<Resources["pool"]> }) {
  return (
    <span
      className="resource-line pool-line"
      title={`${pool.points} of ${pool.max} ${pool.name} left. Techniques spend one per tier; a short or long rest refills it.`}
    >
      <span className="slot-tier">
        <span className="slot-label">{pool.name}</span>
        {Array.from({ length: pool.max }, (_, i) => (
          <span key={i} className={`pip pool${i < pool.points ? " full" : ""}`} aria-hidden="true" />
        ))}
        <span className="num small pool-count">
          {pool.points}/{pool.max}
        </span>
      </span>
    </span>
  );
}

function usesLeft(p: Power, res?: Resources): string | null {
  if (p.tier === 0) return null;
  if (p.kind === "technique") {
    if (res?.pool) return null; // the pool line shows what's left
    return res?.fight_used?.includes(p.id) ? "used this fight" : null;
  }
  if (res?.uses && p.id in res.uses) return `${res.uses[p.id]} left`;
  return null;
}

export function PowerList({ pc }: { pc: Character }) {
  const powers = pc.powers ?? [];
  if (!powers.length) return <p className="muted">No spells or abilities yet.</p>;
  return (
    <>
      <ResourceLine res={pc.resources} />
      <ul className="power-list">
        {powers.map((p) => (
          <li key={p.id}>
            <div className="power-head">
              <strong>{p.name}</strong>
              <span className="muted small">
                {p.kind === "spell" ? "Spell" : "Technique"} · level {levelOfRank(p.level)}
                {p.tier > 0 ? ` · tier ${p.tier}` : ""}
                {usesLeft(p, pc.resources) ? ` · ${usesLeft(p, pc.resources)}` : ""}
              </span>
            </div>
            <p className="power-what">{p.summary}</p>
            {p.description && <p className="muted small">{p.description}</p>}
          </li>
        ))}
      </ul>
    </>
  );
}

/** Ready-to-use check for exploring. */
function readyOutside(p: Power, res?: Resources): string | null {
  if (p.effect === "shield") return "Wards only last through a fight";
  if (p.tier === 0) return null;
  if (p.kind === "technique") {
    if (!res?.pool) return null; // an old save without a pool: free outside fights
    return res.pool.points >= p.tier ? null : `Needs ${p.tier} ${res.pool.name}; rest to refill`;
  }
  if (!res) return "No way to power this";
  if (res.points !== undefined) return res.points >= p.tier ? null : `Needs ${p.tier} points`;
  if (res.uses) return (res.uses[p.id] ?? 0) > 0 ? null : "No uses left until you rest";
  if (res.slots) return Object.entries(res.slots).some(([t, n]) => Number(t) >= p.tier && n > 0) ? null : "No slots left";
  return "No way to power this";
}

export function AbilitiesView({
  worldId,
  state,
  busy,
  onRun,
  onClose,
}: {
  worldId: string;
  state: PlayState;
  busy: string | null;
  onRun: (label: string, fn: () => Promise<PlayState>, said?: string) => Promise<boolean>;
  onClose: () => void;
}) {
  const pc = state.character!;
  const party = [pc, ...state.companions];
  const [text, setText] = useState("");
  const [target, setTarget] = useState(pc.id);
  const powers = pc.powers ?? [];

  const use = async (p: Power) => {
    const said = text.trim() || `I use ${p.name}.`;
    const ok = await onRun(
      p.effect === "heal" ? "Healing…" : "The DM is writing…",
      () => api.useAbility(worldId, p.id, p.effect === "heal" ? target : undefined, text),
      p.effect === "heal" ? undefined : said,
    );
    if (ok) onClose();
  };

  return (
    <div className="gear-view abilities-view">
      <header className="gear-head">
        <div>
          <h2>Spells and abilities</h2>
          <p className="muted">
            Healing works on the spot. Anything else is described to the DM, who tells you what happens. Its cost is
            paid when you use it.
          </p>
          <ResourceLine res={pc.resources} />
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      <label className="field">
        <span>What you do with it (optional)</span>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. I light the way down the well" maxLength={300} />
      </label>
      {party.length > 1 && (
        <label className="field">
          <span>Heal whom</span>
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            {party.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.hp}/{c.max_hp} HP)
              </option>
            ))}
          </select>
        </label>
      )}
      <ul className="power-list">
        {powers.map((p) => {
          const why = readyOutside(p, pc.resources);
          return (
            <li key={p.id}>
              <div className="power-head">
                <strong>{p.name}</strong>
                <button className="btn" disabled={!!busy || !!why} title={why ?? undefined} onClick={() => use(p)}>
                  {why ?? "Use"}
                </button>
              </div>
              <p className="power-what">{p.summary}</p>
              {p.description && <p className="muted small">{p.description}</p>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
