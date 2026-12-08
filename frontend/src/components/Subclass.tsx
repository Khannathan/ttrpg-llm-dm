// Choosing a subclass at level 11: follow a path another hero of the class already made,
// or describe an idea, let the DM draft it, change what you like and take it up.
// The game checks every ability against the class's balance curve when you take it.
import { useEffect, useState } from "react";
import { api, type BookAbility, type PlayState, type SubclassForm, type SubclassOptions } from "../api";
import { levelOfRank } from "../rules";

const TIER = ["At will", "Tier 1", "Tier 2", "Tier 3", "Tier 4", "Tier 5"];
const EFFECT: Record<string, string> = {
  attack: "Spell attack",
  blast: "Blast (foes save)",
  heal: "Heal",
  shield: "Ward (temporary HP)",
  strike: "Weapon strike",
  utility: "Utility (story only)",
};
const AREA = ["blast", "heal", "shield"];
const DAMAGING = ["attack", "blast", "strike"];

export function SubclassView({
  worldId,
  busy,
  onRun,
  onClose,
}: {
  worldId: string;
  busy: string | null;
  onRun: (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;
  onClose: () => void;
}) {
  const [opts, setOpts] = useState<SubclassOptions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [idea, setIdea] = useState("");
  const [form, setForm] = useState<SubclassForm | null>(null);
  const [drafting, setDrafting] = useState(false);

  useEffect(() => {
    api.subclassOptions(worldId).then(setOpts).catch((e) => setError(e.message));
  }, [worldId]);

  if (error && !opts) return <div className="error">{error}</div>;
  if (!opts) return <p className="muted">Reading the paths of your class…</p>;

  const take = async (pick: { subclass_id: string } | { form: SubclassForm }) => {
    const ok = await onRun("Taking up the path…", () => api.chooseSubclass(worldId, pick));
    if (ok) onClose();
  };

  const draft = async () => {
    setError(null);
    setDrafting(true);
    try {
      setForm(await api.draftSubclass(worldId, idea));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDrafting(false);
    }
  };

  const put = <K extends keyof SubclassForm>(k: K, v: SubclassForm[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const putAbility = (i: number, patch: Partial<BookAbility>) =>
    put(
      "abilities",
      form!.abilities.map((a, j) => {
        if (j !== i) return a;
        const next = { ...a, ...patch, summary: undefined };
        const cap = opts.max_tier[String(next.level)] ?? 0;
        if (next.tier > cap) next.tier = cap;
        if (!AREA.includes(next.effect)) next.area = false;
        if (!DAMAGING.includes(next.effect)) next.condition = null;
        return next;
      }),
    );

  return (
    <div className="gear-view subclass-view">
      <header className="gear-head">
        <div>
          <h2>Choose your path</h2>
          <p className="muted">
            {opts.current
              ? `You follow the ${opts.current.name}.`
              : `At level ${opts.hero_level ?? levelOfRank(opts.level)} a ${opts.class.name} takes up a subclass: two or three features and three abilities that arrive between levels ${opts.hero_level ?? levelOfRank(opts.level)} and ${levelOfRank(10)}, on top of the class's own. Spell slots and points stay the same.`}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>

      {opts.subclasses.length > 0 && (
        <section className="level-step">
          <h3>Paths already walked</h3>
          {opts.subclasses.map((s) => (
            <article key={s.id} className="quest-card">
              <h4>{s.name}</h4>
              <p>{s.description}</p>
              <ul className="small">
                {s.features.map((f) => (
                  <li key={f.name}>
                    <strong>{f.name}.</strong> {f.description}
                  </li>
                ))}
              </ul>
              <ol className="book-list">
                {s.abilities.map((a) => (
                  <li key={a.id ?? a.name}>
                    <div className="power-head">
                      <strong>{a.name}</strong>
                      <span className="muted small">
                        Level {levelOfRank(a.level)} · {TIER[a.tier]}
                      </span>
                    </div>
                    <p className="power-what">{a.summary}</p>
                  </li>
                ))}
              </ol>
              {opts.due && (
                <button className="btn btn-primary" disabled={!!busy} onClick={() => take({ subclass_id: s.id! })}>
                  Follow the {s.name}
                </button>
              )}
            </article>
          ))}
        </section>
      )}

      {opts.due && (
        <section className="level-step">
          <h3>{opts.subclasses.length ? "Or make your own" : "Make your path"}</h3>
          <div className="ai-ask">
            <div className="field">
              <label htmlFor="sc-idea">Your idea</label>
              <input
                id="sc-idea"
                type="text"
                maxLength={400}
                value={idea}
                placeholder="Optional, e.g. wardens who bind spirits into their weapons"
                onChange={(e) => setIdea(e.target.value)}
              />
              <span className="hint">The DM drafts a path that fits your class and the world. Nothing is kept until you take it.</span>
            </div>
            <button className="btn" disabled={drafting || !!busy} onClick={draft}>
              {drafting ? "Drafting…" : form ? "Draft again" : "Draft a subclass"}
            </button>
            {drafting && <p className="muted">The DM model is writing. This takes about half a minute.</p>}
          </div>

          {form && (
            <div className="form">
              <div className="field">
                <label htmlFor="sc-name">Name</label>
                <input id="sc-name" type="text" maxLength={80} value={form.name} onChange={(e) => put("name", e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="sc-desc">Description</label>
                <textarea id="sc-desc" className="lore-body short" maxLength={1500} value={form.description} onChange={(e) => put("description", e.target.value)} />
              </div>
              <fieldset className="field plain">
                <legend>Features</legend>
                {form.features.map((f, i) => (
                  <div className="feature-row" key={i}>
                    <input type="text" aria-label={`Feature ${i + 1} name`} maxLength={80} value={f.name} onChange={(e) => put("features", form.features.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                    <textarea aria-label={`Feature ${i + 1} description`} className="lore-body short" maxLength={400} value={f.description} onChange={(e) => put("features", form.features.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)))} />
                  </div>
                ))}
              </fieldset>
              <fieldset className="field plain">
                <legend>Abilities</legend>
                {form.abilities.map((a, i) => {
                  const cap = opts.max_tier[String(a.level)] ?? 0;
                  return (
                    <div className="book-edit-row" key={i}>
                      <div className="field-row">
                        <div className="field">
                          <label htmlFor={`sc-ab-${i}`}>Name</label>
                          <input id={`sc-ab-${i}`} type="text" maxLength={60} value={a.name} onChange={(e) => putAbility(i, { name: e.target.value })} />
                        </div>
                        <div className="field narrow">
                          <label htmlFor={`sc-lvl-${i}`}>Level</label>
                          <select id={`sc-lvl-${i}`} value={a.level} onChange={(e) => putAbility(i, { level: Number(e.target.value) })}>
                            {Array.from({ length: 11 - opts.level }, (_, n) => n + opts.level).map((l) => (
                              <option key={l} value={l}>
                                {levelOfRank(l)}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="field">
                          <label htmlFor={`sc-eff-${i}`}>Effect</label>
                          <select id={`sc-eff-${i}`} value={a.effect} onChange={(e) => putAbility(i, { effect: e.target.value as BookAbility["effect"] })}>
                            {opts.effects.map((x) => (
                              <option key={x} value={x}>
                                {EFFECT[x] ?? x}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="field narrow">
                          <label htmlFor={`sc-tier-${i}`}>Power</label>
                          <select id={`sc-tier-${i}`} value={a.tier} onChange={(e) => putAbility(i, { tier: Number(e.target.value) })}>
                            {Array.from({ length: cap + 1 }, (_, t) => (
                              <option key={t} value={t}>
                                {TIER[t]}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                      <div className="field-row">
                        {AREA.includes(a.effect) && (
                          <label className="choice">
                            <input type="checkbox" checked={a.area} onChange={(e) => putAbility(i, { area: e.target.checked })} />
                            <span>{a.effect === "blast" ? "Hits up to 3 foes" : "Covers the whole party"}</span>
                          </label>
                        )}
                        {DAMAGING.includes(a.effect) && (
                          <div className="field">
                            <label htmlFor={`sc-cond-${i}`}>Leaves foes</label>
                            <select id={`sc-cond-${i}`} value={a.condition ?? ""} onChange={(e) => putAbility(i, { condition: e.target.value || null })}>
                              <option value="">No condition</option>
                              {opts.conditions.map((c) => (
                                <option key={c} value={c} disabled={c === "stunned" && a.tier < 2}>
                                  {c}
                                  {c === "stunned" && a.tier < 2 ? " (tier 2+)" : ""}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </div>
                      <div className="field">
                        <label htmlFor={`sc-desc-${i}`}>What it looks like</label>
                        <input id={`sc-desc-${i}`} type="text" maxLength={300} value={a.description} onChange={(e) => putAbility(i, { description: e.target.value })} />
                      </div>
                      <p className="power-what">{a.summary ?? "The game works out the numbers when you take the path."}</p>
                    </div>
                  );
                })}
              </fieldset>
              <button className="btn btn-primary" disabled={!!busy || !form.name.trim()} onClick={() => take({ form })}>
                Take up the {form.name || "path"}
              </button>
            </div>
          )}
          {error && <div className="error">{error}</div>}
        </section>
      )}
    </div>
  );
}
