// Character creation in five steps: people, class, abilities, who they are, review.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type AbilityMethod, type CharacterChoices, type CharacterOptions, type ClassForm, type DiceRoll, type Entity, type GimmickPreview } from "../api";
import { Markdown } from "../md";
import { AbilityBook } from "./AbilityBook";
import { go } from "../router";
import { ABILITY_NAMES, finalScores, modifier, pointBuySpent, raceBonuses, signed } from "../rules";

const STEPS = ["People", "Class", "Abilities", "Who they are", "Review"];

const ALIGN_GRID = [
  ["lawful good", "neutral good", "chaotic good"],
  ["lawful neutral", "true neutral", "chaotic neutral"],
  ["lawful evil", "neutral evil", "chaotic evil"],
];

function data<T>(e: Entity | undefined, k: string): T | undefined {
  return e?.data[k] as T | undefined;
}

export function CharacterCreator({ worldId }: { worldId: string }) {
  const [opts, setOpts] = useState<CharacterOptions | null>(null);
  const [step, setStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [c, setC] = useState<CharacterChoices>({
    name: "",
    pronouns: "",
    race_id: "",
    class_id: "",
    alignment: "true neutral",
    method: "standard_array",
    base_scores: {},
    roll_id: null,
    skills: [],
    appearance: "",
    personality: "",
    backstory: "",
  });
  const [rolls, setRolls] = useState<DiceRoll[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [making, setMaking] = useState(false);

  useEffect(() => {
    api
      .characterOptions(worldId)
      .then((o) => {
        setOpts(o);
        setC((cur) => ({ ...cur, base_scores: Object.fromEntries(o.abilities.map((a, i) => [a, o.standard_array[i]])) }));
      })
      .catch((e) => setError(e.message));
  }, [worldId]);

  const set = <K extends keyof CharacterChoices>(k: K, v: CharacterChoices[K]) => setC((cur) => ({ ...cur, [k]: v }));

  useEffect(() => {
    document.querySelector(".page")?.scrollTo({ top: 0 });
  }, [step]);

  if (!opts) return <div className="page muted">{error ?? "Gathering the world's peoples and classes…"}</div>;

  const race = opts.races.find((r) => r.id === c.race_id);
  const klass = opts.classes.find((k) => k.id === c.class_id);

  const scoresValid = (() => {
    const vals = Object.values(c.base_scores).sort((a, b) => b - a);
    if (c.method === "standard_array") return JSON.stringify(vals) === JSON.stringify(opts.standard_array);
    if (c.method === "point_buy") return pointBuySpent(c.base_scores, opts.point_buy.costs) <= opts.point_buy.budget;
    const rolled = (rolls ?? []).map((r) => r.total).sort((a, b) => b - a);
    return !!rolls && JSON.stringify(vals) === JSON.stringify(rolled);
  })();

  const canNext = [
    !!race,
    !!klass,
    scoresValid,
    c.name.trim().length > 0 && c.skills.length === opts.skill_choices,
    true,
  ][step];

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      const pc = await api.createCharacter(worldId, c);
      go(`/world/${worldId}/characters/${pc.id}`);
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  };

  return (
    <div className="page">
      <div className="wide creator">
        <ol className="creator-steps" aria-label="Steps">
          {STEPS.map((label, i) => (
            <li key={label} aria-current={i === step ? "step" : undefined} data-done={i < step || undefined}>
              <button className="link-btn" disabled={i > step} onClick={() => setStep(i)}>
                {label}
              </button>
            </li>
          ))}
        </ol>

        <div className="creator-body">
          {step === 0 && (
            <ChoiceList
              title="Choose a people"
              lede="Peoples of this world. Their bonuses are added to your ability scores."
              items={opts.races}
              selected={c.race_id}
              onSelect={(id) => set("race_id", id)}
              facts={(r) => [
                Object.entries(raceBonuses(r))
                  .filter(([, b]) => b !== 0)
                  .map(([a, b]) => `${a} ${signed(b)}`)
                  .join(", "),
                `${data<string>(r, "size")}, speed ${data<number>(r, "speed")} ft`,
                (data<{ name: string }[]>(r, "traits") ?? []).map((t) => t.name).join(", "),
              ]}
            />
          )}
          {step === 1 && making && (
            <ClassMaker
              worldId={worldId}
              abilities={opts.abilities}
              gimmicks={opts.gimmicks ?? []}
              onCancel={() => setMaking(false)}
              onSaved={(k) => {
                setOpts({ ...opts, classes: [...opts.classes, k] });
                set("class_id", k.id);
                setMaking(false);
              }}
            />
          )}
          {step === 1 && !making && (
            <ChoiceList
              title="Choose a class"
              lede="The callings adventurers follow in this world."
              items={opts.classes}
              selected={c.class_id}
              onSelect={(id) => set("class_id", id)}
              detail={(k) => (
                <section className="pick-book">
                  <GimmickPick gimmicks={opts.gimmicks ?? []} klass={k} value={c.gimmick ?? null} onChange={(g) => set("gimmick", g)} />
                  <h4>Spells and abilities, level 1 to 10</h4>
                  <AbilityBook key={k.id} worldId={worldId} classId={k.id} canEdit={false} />
                </section>
              )}
              extra={
                <button type="button" className="pick pick-make" onClick={() => setMaking(true)}>
                  <span className="pick-name">Create your own class</span>
                  <span className="pick-facts">Describe an idea; the DM drafts it and you shape it.</span>
                </button>
              }
              facts={(k) => [
                data<string>(k, "created_by") === "player" ? "Made by you" : "",
                `d${data<number>(k, "hit_die")} hit die, ${data<string>(k, "role")}`,
                gimmickName(opts.gimmicks ?? [], data<string>(k, "gimmick")) ? `Deck: ${gimmickName(opts.gimmicks ?? [], data<string>(k, "gimmick"))}` : "",
                `Best with ${(data<string[]>(k, "primary_abilities") ?? []).join(" and ")}`,
                `Saves: ${(data<string[]>(k, "saving_throws") ?? []).join(", ")} · armor: ${data<string>(k, "armor_training")}`,
              ]}
            />
          )}
          {step === 2 && (
            <AbilityStep
              worldId={worldId}
              opts={opts}
              race={race}
              klass={klass}
              method={c.method}
              scores={c.base_scores}
              rolls={rolls}
              onMethod={(m) => {
                set("method", m);
                set("roll_id", null);
                setRolls(null);
                if (m === "standard_array") set("base_scores", Object.fromEntries(opts.abilities.map((a, i) => [a, opts.standard_array[i]])));
                if (m === "point_buy") set("base_scores", Object.fromEntries(opts.abilities.map((a) => [a, 8])));
              }}
              onScores={(s) => set("base_scores", s)}
              onRolled={(id, r) => {
                setRolls(r);
                set("roll_id", id);
                set("base_scores", Object.fromEntries(opts.abilities.map((a, i) => [a, r[i].total])));
              }}
              onError={setError}
            />
          )}
          {step === 3 && <DetailsStep worldId={worldId} opts={opts} c={c} set={set} onError={setError} />}
          {step === 4 && race && klass && <Review opts={opts} c={c} race={race} klass={klass} />}

          {error && <div className="error">{error}</div>}
          <div className="entry-actions creator-nav">
            {step > 0 && (
              <button className="btn btn-quiet" onClick={() => setStep(step - 1)}>
                Back
              </button>
            )}
            {step < STEPS.length - 1 ? (
              <button className="btn btn-primary" disabled={!canNext} onClick={() => setStep(step + 1)}>
                Next: {STEPS[step + 1]}
              </button>
            ) : (
              <button className="btn btn-primary" disabled={saving} onClick={submit}>
                {saving ? "Creating…" : `Create ${c.name || "character"}`}
              </button>
            )}
          </div>
          {saving && (
            <p className="muted small" role="status">
              The first hero of each class has its spells and abilities written by the DM model. That takes about a
              minute; later heroes of the class are instant.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function droppedIndex(r: DiceRoll): number {
  return r.rolls.length > r.kept.length ? r.rolls.indexOf(Math.min(...r.rolls)) : -1;
}

function gimmickName(list: GimmickPreview[], id: string | undefined): string {
  return list.find((g) => g.id === id)?.name ?? "";
}

/** The hero's deck gimmick: their class's own by default, any other, or none (plain cards). */
function GimmickPick({
  gimmicks,
  klass,
  value,
  onChange,
}: {
  gimmicks: GimmickPreview[];
  klass: Entity;
  value: string | null;
  onChange: (g: string | null) => void;
}) {
  if (!gimmicks.length) return null;
  const own = data<string>(klass, "gimmick");
  const word = data<string>(klass, "gimmick_word");
  const shown = gimmicks.find((g) => g.id === (value ?? own));
  return (
    <div className="gimmick-pick">
      <h4>Deck gimmick</h4>
      <div className="field">
        <label htmlFor="cc-gimmick">The mechanic your deck is built around</label>
        <select id="cc-gimmick" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">{own ? `The class's own: ${gimmickName(gimmicks, own)}` : "The class's own"}</option>
          {gimmicks
            .filter((g) => g.id !== own)
            .map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          <option value="none">None (plain cards)</option>
        </select>
        <span className="hint">Any hero may take any gimmick. You can change it later on your deck screen, out of a fight.</span>
      </div>
      {value === "none" ? (
        <p className="muted small">Weapon, Guard and ability cards only, with no gimmick of their own.</p>
      ) : shown ? (
        <div className="gimmick-preview">
          <p>
            <strong>{shown.name}</strong>
            {shown.id === own && word && word !== shown.resource ? ` (this class calls it ${word})` : ""}. {shown.blurb}
          </p>
          <p className="muted small">You start with:</p>
          <ul className="gimmick-starters">
            {shown.starters.map((st) => (
              <li key={st.name}>
                <strong>{st.name}</strong> <span className="muted">({st.cost})</span> {st.text}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function ChoiceList({
  title,
  lede,
  items,
  selected,
  onSelect,
  facts,
  extra,
  detail,
}: {
  title: string;
  lede: string;
  items: Entity[];
  selected: string;
  onSelect: (id: string) => void;
  facts: (e: Entity) => string[];
  extra?: ReactNode;
  detail?: (e: Entity) => ReactNode;
}) {
  const current = items.find((i) => i.id === selected);
  return (
    <div className="choice-layout">
      <div>
        <h2>{title}</h2>
        <p className="muted">{lede}</p>
        <div className="pick-list" role="radiogroup" aria-label={title}>
          {items.map((e) => (
            <label key={e.id} className="pick" data-selected={e.id === selected || undefined}>
              <input type="radio" name={title} checked={e.id === selected} onChange={() => onSelect(e.id)} />
              <span className="pick-name">{e.name}</span>
              <span className="pick-facts">{facts(e).filter(Boolean).join(" · ")}</span>
            </label>
          ))}
          {extra}
        </div>
      </div>
      <aside className="pick-detail">
        {current ? (
          <>
            <h3>{current.name}</h3>
            <p>{String(current.data.description ?? "")}</p>
            {Array.isArray(current.data.traits) && (
              <Markdown text={(current.data.traits as { name: string; description: string }[]).map((t) => `- **${t.name}.** ${t.description}`).join("\n")} />
            )}
            {Array.isArray(current.data.features) && (
              <Markdown text={(current.data.features as { name: string; description: string }[]).map((t) => `- **${t.name}.** ${t.description}`).join("\n")} />
            )}
            {detail?.(current)}
          </>
        ) : (
          <p className="muted">Pick one to read about it.</p>
        )}
      </aside>
    </div>
  );
}

const ROLES: { value: string; label: string; what: string }[] = [
  { value: "martial", label: "Martial", what: "Armored fighter. d10 hit die, heavy armor, Constitution saves." },
  { value: "skirmisher", label: "Skirmisher", what: "Quick and sly. d8 hit die, light armor, Dexterity saves." },
  { value: "caster", label: "Caster", what: "Magic first. d6 hit die, no armor, Wisdom saves." },
  { value: "support", label: "Support", what: "Healer or leader. d8 hit die, medium armor, Wisdom saves." },
  { value: "hybrid", label: "Hybrid", what: "Weapons and magic together. d8 hit die, medium armor, Constitution saves." },
];

const BLANK: ClassForm = {
  name: "",
  description: "",
  role: "hybrid",
  key_ability: "STR",
  uses_magic: false,
  magic_source: "",
  resource_name: "",
  features: [{ name: "", description: "" }],
};

// Roles whose techniques spend from a pool, and the name it gets if left blank.
const POOL_DEFAULT: Record<string, string> = { martial: "Grit", skirmisher: "Edge", hybrid: "Focus" };

function ClassMaker({
  worldId,
  abilities,
  gimmicks,
  onCancel,
  onSaved,
}: {
  worldId: string;
  abilities: string[];
  gimmicks: GimmickPreview[];
  onCancel: () => void;
  onSaved: (k: Entity) => void;
}) {
  const [concept, setConcept] = useState("");
  const [form, setForm] = useState<ClassForm | null>(null);
  const [busy, setBusy] = useState<"draft" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const put = <K extends keyof ClassForm>(k: K, v: ClassForm[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const putFeature = (i: number, k: "name" | "description", v: string) =>
    put("features", form!.features.map((f, j) => (j === i ? { ...f, [k]: v } : f)));

  const draft = async () => {
    setError(null);
    setBusy("draft");
    try {
      const d = await api.draftClass(worldId, concept);
      setForm({ ...BLANK, ...d.form, features: d.form.features?.length ? d.form.features : BLANK.features });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    if (!form) return;
    setError(null);
    setBusy("save");
    try {
      onSaved(await api.createClass(worldId, form));
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  };

  const role = ROLES.find((r) => r.value === form?.role);
  const canSave = !!form && form.name.trim() && form.features.some((f) => f.name.trim()) && !busy;

  return (
    <div className="form class-maker">
      <h2>Create your own class</h2>
      <p className="muted">
        Describe the kind of hero you want to be. The DM drafts a class that fits this world, and you can change any of
        it. Its role sets the hit die, armor and saves; its spells and abilities come from the same balance templates as
        every other class, so the features you write shape the story rather than the numbers.
      </p>
      <div className="ai-ask">
        <div className="field">
          <label htmlFor="cm-idea">Your idea</label>
          <textarea
            id="cm-idea"
            className="lore-body short"
            maxLength={400}
            value={concept}
            placeholder="e.g. a lighthouse keeper who fights with lantern-fire and old sea charms"
            onChange={(e) => setConcept(e.target.value)}
          />
        </div>
        <div className="entry-actions">
          <button type="button" className="btn" onClick={draft} disabled={busy !== null || concept.trim().length < 3}>
            {busy === "draft" ? "Drafting…" : form ? "Draft again" : "Draft my class"}
          </button>
          {!form && (
            <button type="button" className="btn btn-quiet" onClick={() => setForm({ ...BLANK })}>
              Start from a blank class
            </button>
          )}
        </div>
        {busy === "draft" && <p className="muted">The DM model is writing. This takes about half a minute.</p>}
      </div>

      {form && (
        <>
          <div className="field">
            <label htmlFor="cm-name">Name</label>
            <input id="cm-name" type="text" maxLength={80} value={form.name} onChange={(e) => put("name", e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="cm-desc">Description</label>
            <textarea id="cm-desc" className="lore-body short" maxLength={1500} value={form.description} onChange={(e) => put("description", e.target.value)} />
          </div>
          <div className="field-row">
            <div className="field">
              <label htmlFor="cm-role">Role</label>
              <select id="cm-role" value={form.role} onChange={(e) => put("role", e.target.value)}>
                {ROLES.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
              {role && <span className="hint">{role.what}</span>}
            </div>
            <div className="field">
              <label htmlFor="cm-key">Key ability</label>
              <select id="cm-key" value={form.key_ability} onChange={(e) => put("key_ability", e.target.value)}>
                {abilities.map((a) => (
                  <option key={a} value={a}>
                    {ABILITY_NAMES[a] ?? a}
                  </option>
                ))}
              </select>
              <span className="hint">The score your class leans on most.</span>
            </div>
          </div>
          <div className="field-row">
            <label className="choice">
              <input type="checkbox" checked={form.uses_magic} onChange={(e) => put("uses_magic", e.target.checked)} />
              <span>Uses magic</span>
            </label>
            {form.uses_magic && (
              <div className="field">
                <label htmlFor="cm-source">Where the power comes from</label>
                <input id="cm-source" type="text" maxLength={120} value={form.magic_source} onChange={(e) => put("magic_source", e.target.value)} />
              </div>
            )}
          </div>
          {POOL_DEFAULT[form.role] && (
            <div className="field">
              <label htmlFor="cm-pool">What its techniques draw on</label>
              <input
                id="cm-pool"
                type="text"
                maxLength={40}
                value={form.resource_name ?? ""}
                placeholder={POOL_DEFAULT[form.role]}
                onChange={(e) => put("resource_name", e.target.value)}
              />
              <span className="hint">
                A pool like Grit, Ki or Fury. Techniques spend one point per tier; it grows each level{form.role === "hybrid" ? " (half as fast for hybrids, who also cast)" : ""} and a short rest refills it.
              </span>
            </div>
          )}
          {gimmicks.length > 0 && (
            <div className="field">
              <label htmlFor="cm-gimmick">Deck gimmick</label>
              <select id="cm-gimmick" value={form.gimmick ?? ""} onChange={(e) => put("gimmick", e.target.value)}>
                <option value="">Let the game pick one for its role</option>
                {gimmicks.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </select>
              <span className="hint">{gimmicks.find((g) => g.id === form.gimmick)?.blurb ?? "The mechanic its heroes' decks are built around."}</span>
            </div>
          )}
          {form.gimmick && (
            <div className="field">
              <label htmlFor="cm-gword">What the class calls its {gimmicks.find((g) => g.id === form.gimmick)?.resource ?? "resource"}</label>
              <input
                id="cm-gword"
                type="text"
                maxLength={18}
                value={form.gimmick_word ?? ""}
                placeholder={gimmicks.find((g) => g.id === form.gimmick)?.resource}
                onChange={(e) => put("gimmick_word", e.target.value)}
              />
              <span className="hint">One or two words. Cards keep the rule's own word; the battle bar shows both.</span>
            </div>
          )}
          <fieldset className="field plain">
            <legend>Features ({form.features.length} of 4)</legend>
            {form.features.map((f, i) => (
              <div className="feature-row" key={i}>
                <input type="text" aria-label={`Feature ${i + 1} name`} maxLength={80} value={f.name} placeholder="Name" onChange={(e) => putFeature(i, "name", e.target.value)} />
                <textarea aria-label={`Feature ${i + 1} description`} className="lore-body short" maxLength={400} value={f.description} placeholder="What it lets your hero do" onChange={(e) => putFeature(i, "description", e.target.value)} />
                {form.features.length > 1 && (
                  <button type="button" className="link-btn" onClick={() => put("features", form.features.filter((_, j) => j !== i))}>
                    Remove
                  </button>
                )}
              </div>
            ))}
            {form.features.length < 4 && (
              <button type="button" className="link-btn" onClick={() => put("features", [...form.features, { name: "", description: "" }])}>
                Add a feature
              </button>
            )}
          </fieldset>
        </>
      )}

      {error && <div className="error">{error}</div>}
      <div className="entry-actions">
        <button type="button" className="btn btn-quiet" onClick={onCancel}>
          Back to the world's classes
        </button>
        {form && (
          <button type="button" className="btn btn-primary" onClick={save} disabled={!canSave}>
            {busy === "save" ? "Saving…" : "Save and choose this class"}
          </button>
        )}
      </div>
    </div>
  );
}

function AbilityStep({
  worldId,
  opts,
  race,
  klass,
  method,
  scores,
  rolls,
  onMethod,
  onScores,
  onRolled,
  onError,
}: {
  worldId: string;
  opts: CharacterOptions;
  race?: Entity;
  klass?: Entity;
  method: AbilityMethod;
  scores: Record<string, number>;
  rolls: DiceRoll[] | null;
  onMethod: (m: AbilityMethod) => void;
  onScores: (s: Record<string, number>) => void;
  onRolled: (id: string, r: DiceRoll[]) => void;
  onError: (e: string | null) => void;
}) {
  const bonus = raceBonuses(race);
  const finals = finalScores(scores, race);
  const primary = (klass?.data.primary_abilities as string[] | undefined) ?? [];
  const spent = pointBuySpent(scores, opts.point_buy.costs);
  const pool = method === "standard_array" ? opts.standard_array : (rolls ?? []).map((r) => r.total);

  // Swap values between abilities so each value from the pool is used once.
  const assign = (ability: string, value: number) => {
    const other = Object.keys(scores).find((a) => a !== ability && scores[a] === value);
    const next = { ...scores, [ability]: value };
    if (other) next[other] = scores[ability];
    onScores(next);
  };

  const roll = async () => {
    onError(null);
    try {
      const r = await api.rollAbilities(worldId);
      onRolled(r.roll_id, r.rolls);
    } catch (e) {
      onError((e as Error).message);
    }
  };

  return (
    <div>
      <h2>Set ability scores</h2>
      <fieldset className="field plain">
        <legend className="sr-only">Method</legend>
        <div className="choices">
          {(
            [
              ["standard_array", "Standard array"],
              ["point_buy", "Point buy"],
              ["roll", "Roll 4d6"],
            ] as [AbilityMethod, string][]
          ).map(([m, label]) => (
            <label className="choice" key={m}>
              <input type="radio" name="method" checked={method === m} onChange={() => onMethod(m)} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <p className="muted">
        {method === "standard_array" && `Place ${opts.standard_array.join(", ")} where you want them.`}
        {method === "point_buy" && `Spend ${opts.point_buy.budget} points. Scores run from 8 to 15; higher scores cost more.`}
        {method === "roll" && "The game rolls four six-sided dice six times and keeps the best three of each. You place the results."}
        {primary.length > 0 && ` ${klass?.name} relies most on ${primary.map((p) => ABILITY_NAMES[p]).join(" and ")}.`}
      </p>
      {method === "point_buy" && (
        <p className={spent > opts.point_buy.budget ? "status-note failed" : "status-note"}>
          {opts.point_buy.budget - spent} of {opts.point_buy.budget} points left
        </p>
      )}
      {method === "roll" && (
        <div className="dice-tray">
          <button className="btn" onClick={roll}>
            {rolls ? "Roll again" : "Roll the dice"}
          </button>
          {rolls && (
            <ul aria-label="Rolls">
              {rolls.map((r, i) => (
                <li key={i} title={r.detail}>
                  <strong>{r.total}</strong>
                  <span>
                    {r.rolls.map((d, j) => (
                      <span key={j} className={j === droppedIndex(r) ? "die dropped" : "die"}>
                        {d}
                      </span>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {(method !== "roll" || rolls) && (
        <table className="ability-table">
          <thead>
            <tr>
              <th scope="col">Ability</th>
              <th scope="col">Base</th>
              <th scope="col">{race?.name ?? "People"}</th>
              <th scope="col">Score</th>
              <th scope="col">Modifier</th>
            </tr>
          </thead>
          <tbody>
            {opts.abilities.map((a) => (
              <tr key={a} data-primary={primary.includes(a) || undefined}>
                <th scope="row">{ABILITY_NAMES[a]}</th>
                <td>
                  {method === "point_buy" ? (
                    <span className="stepper">
                      <button className="btn btn-quiet" aria-label={`Lower ${ABILITY_NAMES[a]}`} disabled={scores[a] <= 8} onClick={() => onScores({ ...scores, [a]: scores[a] - 1 })}>
                        −
                      </button>
                      <span className="num">{scores[a]}</span>
                      <button
                        className="btn btn-quiet"
                        aria-label={`Raise ${ABILITY_NAMES[a]}`}
                        disabled={scores[a] >= 15 || spent - opts.point_buy.costs[String(scores[a])] + opts.point_buy.costs[String(scores[a] + 1)] > opts.point_buy.budget}
                        onClick={() => onScores({ ...scores, [a]: scores[a] + 1 })}
                      >
                        +
                      </button>
                    </span>
                  ) : (
                    <select aria-label={`${ABILITY_NAMES[a]} score`} value={scores[a]} onChange={(e) => assign(a, Number(e.target.value))}>
                      {[...new Set(pool)]
                        .sort((x, y) => y - x)
                        .map((v) => (
                          <option key={v} value={v}>
                            {v}
                          </option>
                        ))}
                    </select>
                  )}
                </td>
                <td className="num">{bonus[a] ? signed(bonus[a]) : ""}</td>
                <td className="num score">{finals[a]}</td>
                <td className="num">{signed(modifier(finals[a]))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function DetailsStep({
  worldId,
  opts,
  c,
  set,
  onError,
}: {
  worldId: string;
  opts: CharacterOptions;
  c: CharacterChoices;
  set: <K extends keyof CharacterChoices>(k: K, v: CharacterChoices[K]) => void;
  onError: (e: string | null) => void;
}) {
  const [notes, setNotes] = useState("");
  const [drafting, setDrafting] = useState(false);
  const toggleSkill = (s: string) => {
    if (c.skills.includes(s)) set("skills", c.skills.filter((x) => x !== s));
    else if (c.skills.length < opts.skill_choices) set("skills", [...c.skills, s]);
  };

  const draft = async () => {
    onError(null);
    setDrafting(true);
    try {
      const d = await api.backstory(worldId, {
        name: c.name || "the hero",
        pronouns: c.pronouns,
        race_id: c.race_id,
        class_id: c.class_id,
        alignment: c.alignment,
        notes,
      });
      set("backstory", d.backstory);
      set("appearance", d.appearance);
      set("personality", d.personality);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setDrafting(false);
    }
  };

  return (
    <div className="form">
      <h2>Who they are</h2>
      <div className="field-row">
        <div className="field">
          <label htmlFor="pc-name">Name</label>
          <input id="pc-name" type="text" maxLength={60} value={c.name} onChange={(e) => set("name", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="pc-pronouns">Pronouns</label>
          <input id="pc-pronouns" type="text" maxLength={30} value={c.pronouns} placeholder="Optional" onChange={(e) => set("pronouns", e.target.value)} />
        </div>
      </div>

      <fieldset className="field plain">
        <legend>Alignment</legend>
        <div className="align-grid" role="radiogroup" aria-label="Alignment">
          {ALIGN_GRID.flat().map((a) => (
            <label key={a} className="align-cell" data-selected={c.alignment === a || undefined}>
              <input type="radio" name="alignment" checked={c.alignment === a} onChange={() => set("alignment", a)} />
              <span>{a === "true neutral" ? "Neutral" : a[0].toUpperCase() + a.slice(1)}</span>
            </label>
          ))}
        </div>
        <span className="hint">Lawful to chaotic runs left to right; good to evil runs top to bottom. Companions and townsfolk react to it.</span>
      </fieldset>

      <fieldset className="field plain">
        <legend>
          Checks you're trained in ({c.skills.length} of {opts.skill_choices})
        </legend>
        <div className="choices">
          {Object.entries(opts.skills).map(([s, ab]) => (
            <label className="choice" key={s}>
              <input type="checkbox" checked={c.skills.includes(s)} disabled={!c.skills.includes(s) && c.skills.length >= opts.skill_choices} onChange={() => toggleSkill(s)} />
              <span>
                {s} <small className="muted">{ab}</small>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="ai-ask">
        <div className="field">
          <label htmlFor="bs-notes">Ask the AI for a backstory</label>
          <input id="bs-notes" type="text" maxLength={1000} value={notes} placeholder="Optional, e.g. raised by smugglers, owes a debt to a temple" onChange={(e) => setNotes(e.target.value)} />
          <span className="hint">It drafts a backstory, look and personality from your world's lore. Edit anything below.</span>
        </div>
        <button type="button" className="btn" onClick={draft} disabled={drafting}>
          {drafting ? "Writing a draft…" : "Write a draft"}
        </button>
        {drafting && <p className="muted">The DM model is writing. This can take a minute.</p>}
      </div>
      <div className="field">
        <label htmlFor="pc-look">Appearance</label>
        <textarea id="pc-look" className="lore-body short" maxLength={1000} value={c.appearance} onChange={(e) => set("appearance", e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="pc-pers">Personality</label>
        <textarea id="pc-pers" className="lore-body short" maxLength={1000} value={c.personality} onChange={(e) => set("personality", e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="pc-story">Backstory</label>
        <textarea id="pc-story" className="lore-body" maxLength={6000} value={c.backstory} onChange={(e) => set("backstory", e.target.value)} />
      </div>
    </div>
  );
}

function Review({ opts, c, race, klass }: { opts: CharacterOptions; c: CharacterChoices; race: Entity; klass: Entity }) {
  const finals = useMemo(() => finalScores(c.base_scores, race), [c.base_scores, race]);
  const hitDie = Number(klass.data.hit_die);
  const hp = Math.max(1, hitDie + modifier(finals.CON));
  return (
    <div>
      <h2>{c.name}</h2>
      <p className="lede">
        {c.alignment[0].toUpperCase() + c.alignment.slice(1)} {race.name} {klass.name}
        {c.pronouns ? ` (${c.pronouns})` : ""}
      </p>
      <div className="stat-strip">
        {opts.abilities.map((a) => (
          <div key={a} className="stat">
            <span className="stat-label">{a}</span>
            <span className="stat-score">{finals[a]}</span>
            <span className="stat-mod">{signed(modifier(finals[a]))}</span>
          </div>
        ))}
      </div>
      <dl className="facts">
        <dt>Hit points</dt>
        <dd>{hp}</dd>
        <dt>Armor class</dt>
        <dd>{10 + modifier(finals.DEX)} (unarmored)</dd>
        <dt>Trained checks</dt>
        <dd>{c.skills.join(", ")}</dd>
      </dl>
      {c.backstory && <Markdown text={c.backstory} />}
      <p className="muted">The game works out the full sheet when you create the character. You start in the opening town with a little gold; gear and shops come in a later update.</p>
    </div>
  );
}
