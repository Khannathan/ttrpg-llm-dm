// The level-up screen: hit points (average or rolled), ability increases at 16 and 36,
// and the class feature that arrives. The game does the math; this only collects choices.
import { useEffect, useState } from "react";
import { api, type LevelPreview, type PlayState } from "../api";

const ABILITY_NAMES: Record<string, string> = {
  STR: "Strength",
  DEX: "Dexterity",
  CON: "Constitution",
  INT: "Intelligence",
  WIS: "Wisdom",
  CHA: "Charisma",
};

export function LevelUpView({
  worldId,
  pc,
  busy,
  onRun,
  onClose,
}: {
  worldId: string;
  pc: PlayState["character"] & object;
  busy: string | null;
  onRun: (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;
  onClose: () => void;
}) {
  const [preview, setPreview] = useState<LevelPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hp, setHp] = useState<"average" | "roll">("average");
  const [split, setSplit] = useState<"two" | "one">("two");
  const [first, setFirst] = useState<string>("");
  const [second, setSecond] = useState<string>("");
  const [knack, setKnack] = useState<string>("");

  useEffect(() => {
    api
      .levelPreview(worldId)
      .then(setPreview)
      .catch((e) => setError(e.message));
  }, [worldId, pc.level]);

  if (error) return <div className="error">{error}</div>;
  if (!preview) return <p className="muted">Counting your experience…</p>;
  const next = preview.next;
  if (!next)
    return (
      <div className="gear-view level-view">
        <p className="muted">No level is waiting. You'll be told when you have enough experience.</p>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </div>
    );

  const room = (a: string, n: number) => pc.abilities[a].score + n <= 20;
  const increases: Record<string, number> = {};
  if (next.increase) {
    if (split === "two" && first) increases[first] = 2;
    if (split === "one") {
      if (first) increases[first] = 1;
      if (second && second !== first) increases[second] = 1;
    }
  }
  const total = Object.values(increases).reduce((a, b) => a + b, 0);
  const ready = (!next.increase || total === 2) && (!next.knacks.length || !!knack);

  const submit = async () => {
    const ok = await onRun("Leveling up…", () => api.levelUp(worldId, { hp, increases, ...(knack ? { knack } : {}) }));
    if (ok) onClose();
  };

  return (
    <div className="gear-view level-view">
      <header className="gear-head">
        <div>
          <h2>Level {next.level}</h2>
          <p className="muted">
            {pc.name} has {preview.status.xp} XP, enough for level {next.level}.
            {preview.status.pending > 1 ? ` You have ${preview.status.pending} levels waiting; take them one at a time.` : ""}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>

      <section className="level-step">
        <h3>This level</h3>
        <p>{next.step.text}</p>
        {next.knacks.length > 0 && (
          <div className="choices" role="radiogroup" aria-label="Knack">
            {next.knacks.map((k) => (
              <label key={k.id} className="choice">
                <input type="radio" name="knack" disabled={k.picks >= k.max} checked={knack === k.id} onChange={() => setKnack(k.id)} />
                <span>
                  <strong>{k.name}</strong> {k.text}{" "}
                  <span className="muted small">
                    ({k.picks}/{k.max})
                  </span>
                </span>
              </label>
            ))}
          </div>
        )}
      </section>

      <section className="level-step">
        <h3>Hit points</h3>
        <div className="choices" role="radiogroup" aria-label="Hit points">
          <label className="choice">
            <input type="radio" name="hp" checked={hp === "average"} onChange={() => setHp("average")} />
            <span>Take the average: +{next.hp_average}</span>
          </label>
          <label className="choice">
            <input type="radio" name="hp" checked={hp === "roll"} onChange={() => setHp("roll")} />
            <span>
              Roll a d{next.hit_die}: +{next.hp_roll_range[0]} to +{next.hp_roll_range[1]}
            </span>
          </label>
        </div>
      </section>

      {next.increase && (
        <section className="level-step">
          <h3>Ability increase</h3>
          <div className="choices" role="radiogroup" aria-label="Kind of increase">
            <label className="choice">
              <input type="radio" name="split" checked={split === "two"} onChange={() => {
                  setSplit("two");
                  setSecond("");
                }} />
              <span>+2 to one ability</span>
            </label>
            <label className="choice">
              <input type="radio" name="split" checked={split === "one"} onChange={() => setSplit("one")} />
              <span>+1 to two abilities</span>
            </label>
          </div>
          <div className="ability-picks">
            {Object.keys(ABILITY_NAMES).map((a) => {
              const n = split === "two" ? 2 : 1;
              const picked = increases[a] ?? 0;
              const full = !picked && !room(a, n);
              return (
                <button
                  key={a}
                  className="ability-pick"
                  aria-pressed={!!picked}
                  disabled={full}
                  title={full ? "Scores can't go above 20" : undefined}
                  onClick={() => {
                    if (split === "two") setFirst(first === a ? "" : a);
                    else if (first === a) setFirst("");
                    else if (second === a) setSecond("");
                    else if (!first) setFirst(a);
                    else setSecond(a);
                  }}
                >
                  <span>{ABILITY_NAMES[a]}</span>
                  <span className="num">
                    {pc.abilities[a].score}
                    {picked ? ` → ${pc.abilities[a].score + picked}` : ""}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      <section className="level-step">
        <h3>What else changes</h3>
        <ul className="level-gains">
          {next.proficiency_bonus > pc.proficiency_bonus && (
            <li>Proficiency bonus rises to +{next.proficiency_bonus}: better attacks, trained skills and saves.</li>
          )}
          {next.features.map((f) => (
            <li key={f.name}>
              <strong>{f.name}.</strong> {f.description}
            </li>
          ))}
          {next.powers.map((f) => (
            <li key={f.name}>
              New {f.kind === "spell" ? "spell" : "technique"}: <strong>{f.name}.</strong> {f.description}
            </li>
          ))}
          {next.resources && <li>{next.resources.charAt(0).toUpperCase() + next.resources.slice(1)}.</li>}
          {next.proficiency_bonus <= pc.proficiency_bonus && next.features.length === 0 && next.powers.length === 0 && !next.resources && (
            <li className="muted">Tougher, and a step closer to the next feature.</li>
          )}
        </ul>
      </section>

      <button className="btn btn-primary" disabled={!ready || !!busy} onClick={submit}>
        {ready ? `Reach level ${next.level}` : "Choose your increase first"}
      </button>
    </div>
  );
}
