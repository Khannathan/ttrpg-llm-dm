// Spells and abilities: the list on the sheet, what's left to spend, and using them
// while exploring. The game works out every number; these only show and send choices.
import { useState } from "react";
import { api, type Character, type PlayState, type Power, type Resources } from "../api";
import { levelOfRank } from "../rules";

/** Focus as pips ("Focus ●●●○ 3/4") plus how many limited uses are left. */
export function ResourceLine({ res }: { res?: Resources }) {
  if (!res?.focus) return null;
  const max = Object.values(res.uses_max ?? {}).reduce((a, n) => a + n, 0);
  const left = Object.values(res.uses ?? {}).reduce((a, n) => a + n, 0);
  return (
    <>
      <PoolLine pool={res.focus} />
      {max > 0 && (
        <span className="resource-line num small" title="Your biggest abilities come back when you make camp">
          Limited uses {left} of {max}
        </span>
      )}
    </>
  );
}

/** Focus as pips: it fills at the start of every fight. */
export function PoolLine({ pool }: { pool: NonNullable<Resources["focus"]> }) {
  return (
    <span
      className="resource-line pool-line"
      title={`${pool.points} of ${pool.max} ${pool.name} left. Abilities spend one per tier; it fills again at the start of every fight.`}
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
  if (res?.uses && p.id in res.uses) return `${res.uses[p.id]} left until camp`;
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

/** Ready-to-use check for exploring: Focus abilities are free outside a fight. */
function readyOutside(p: Power, res?: Resources): string | null {
  if (p.effect === "shield") return "Wards only last through a fight";
  if (res?.uses && p.id in res.uses) return res.uses[p.id] > 0 ? null : "No uses left until you make camp";
  return null;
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
