// Reviewing world creation one step at a time: look over what the model made, edit it,
// have parts rewritten or the whole step redone, then continue (app/worldgen/review.py).
import { CensusTable } from "./Census";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, review, type Entity, type JsonSchema, type ReviewPart, type ReviewState } from "../api";
import { MapEditor } from "./Editor";
import { useJob } from "./Chronicle";

type Json = unknown;

const LONG_KEYS = /description|premise|summary|narration|text|history|culture|appearance|personality|secret|wants|goals/i;

function humanize(key: string) {
  const s = key.replace(/_/g, " ");
  return s[0].toUpperCase() + s.slice(1);
}

function resolve(schema: JsonSchema | undefined, defs: Record<string, JsonSchema>): JsonSchema {
  if (!schema) return {};
  if (schema.$ref) return resolve(defs[schema.$ref.split("/").pop() ?? ""], defs);
  if (schema.anyOf) return resolve(schema.anyOf.find((s) => s.type !== "null") ?? schema.anyOf[0], defs);
  return schema;
}

function blank(schema: JsonSchema, defs: Record<string, JsonSchema>): Json {
  const s = resolve(schema, defs);
  if (s.enum) return s.enum[0];
  if (s.type === "object" || s.properties)
    return Object.fromEntries(Object.entries(s.properties ?? {}).map(([k, v]) => [k, blank(v, defs)]));
  if (s.type === "array") return [];
  if (s.type === "integer" || s.type === "number") return s.minimum ?? 0;
  if (s.type === "boolean") return false;
  return "";
}

/** A form for any value, shaped by its JSON schema: text, numbers, choices, lists, groups. */
function ValueEditor({
  name,
  value,
  schema,
  defs,
  onChange,
}: {
  name: string;
  value: Json;
  schema: JsonSchema | undefined;
  defs: Record<string, JsonSchema>;
  onChange: (v: Json) => void;
}) {
  const s = resolve(schema, defs);
  const label = s.title && !/^[A-Z][a-z]+[A-Z]/.test(s.title) ? s.title : humanize(name);
  if (s.enum) {
    return (
      <div className="field">
        <label>{label}</label>
        <select value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
          {s.enum.map((o) => (
            <option key={o} value={o}>
              {humanize(String(o))}
            </option>
          ))}
        </select>
      </div>
    );
  }
  if (s.type === "boolean" || typeof value === "boolean") {
    return (
      <label className="check-row">
        <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
        <span>{label}</span>
      </label>
    );
  }
  if (s.type === "integer" || s.type === "number" || typeof value === "number") {
    return (
      <div className="field">
        <label>{label}</label>
        <input
          type="number"
          min={s.minimum}
          max={s.maximum}
          value={Number(value ?? 0)}
          onChange={(e) => onChange(e.target.value === "" ? 0 : Number(e.target.value))}
        />
      </div>
    );
  }
  if (s.type === "array" || Array.isArray(value)) {
    const items = (Array.isArray(value) ? value : []) as Json[];
    const itemSchema = s.items;
    const max = s.maxItems ?? Infinity;
    const min = s.minItems ?? 0;
    return (
      <fieldset className="field review-list">
        <legend>{label}</legend>
        {items.map((item, i) => (
          <div className="review-item" key={i}>
            <ValueEditor
              name={`${name.replace(/s$/, "")} ${i + 1}`}
              value={item}
              schema={itemSchema}
              defs={defs}
              onChange={(v) => onChange(items.map((x, j) => (j === i ? v : x)))}
            />
            {items.length > min && (
              <button type="button" className="btn btn-quiet btn-danger small" onClick={() => onChange(items.filter((_, j) => j !== i))}>
                Remove
              </button>
            )}
          </div>
        ))}
        {items.length < max && (
          <button
            type="button"
            className="btn btn-quiet small"
            onClick={() => onChange([...items, items.length ? structuredClone(items[items.length - 1]) : blank(itemSchema ?? {}, defs)])}
          >
            Add
          </button>
        )}
      </fieldset>
    );
  }
  if (s.type === "object" || s.properties || (value && typeof value === "object")) {
    const obj = (value ?? {}) as Record<string, Json>;
    const keys = Object.keys(s.properties ?? obj).filter((k) => !k.startsWith("_"));
    return (
      <div className="review-object">
        {keys.map((k) => (
          <ValueEditor key={k} name={k} value={obj[k]} schema={s.properties?.[k]} defs={defs} onChange={(v) => onChange({ ...obj, [k]: v })} />
        ))}
      </div>
    );
  }
  const text = String(value ?? "");
  const long = text.length > 70 || LONG_KEYS.test(name);
  return (
    <div className="field">
      <label>{label}</label>
      {long ? (
        <textarea value={text} rows={Math.min(8, Math.max(2, Math.ceil(text.length / 80)))} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input type="text" value={text} onChange={(e) => onChange(e.target.value)} />
      )}
    </div>
  );
}

function blurb(item: Record<string, Json>): string {
  for (const k of ["description", "premise", "summary", "tagline", "occupation", "text", "culture"]) {
    if (typeof item[k] === "string" && item[k]) return item[k] as string;
  }
  return "";
}

function PartView({
  worldId,
  part,
  busy,
  onState,
  onJob,
  onError,
}: {
  worldId: string;
  part: ReviewPart;
  busy: boolean;
  onState: (s: ReviewState) => void;
  onJob: (id: string) => void;
  onError: (m: string | null) => void;
}) {
  const [draft, setDraft] = useState<Record<string, Json>>(part.data);
  const [dirty, setDirty] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [rewriteText, setRewriteText] = useState("");
  const [addText, setAddText] = useState("");
  const defs = part.schema.$defs ?? {};

  useEffect(() => {
    setDraft(part.data);
    setDirty(false);
    setPicked([]);
  }, [part.data]);

  const change = (d: Record<string, Json>) => {
    setDraft(d);
    setDirty(true);
  };
  const act = async (fn: () => Promise<unknown>) => {
    onError(null);
    try {
      await fn();
    } catch (e) {
      onError((e as Error).message);
    }
  };
  const save = () => act(async () => onState(await review.save(worldId, part.key, draft)));

  const saveBar = dirty && (
    <div className="review-save">
      <span className="muted">You have unsaved edits.</span>
      <button className="btn btn-primary" disabled={busy} onClick={save}>
        Save edits
      </button>
      <button className="btn btn-quiet" onClick={() => (setDraft(part.data), setDirty(false))}>
        Undo
      </button>
    </div>
  );

  if (!part.list) {
    return (
      <section className="review-part">
        <h2>{part.label}</h2>
        <ValueEditor name={part.label} value={draft} schema={part.schema} defs={defs} onChange={(v) => change(v as Record<string, Json>)} />
        {saveBar}
      </section>
    );
  }

  const listKey = part.list;
  const items = (draft[listKey] ?? []) as Record<string, Json>[];
  const itemSchema = resolve(part.schema.properties?.[listKey], defs).items;
  const toggle = (i: number) => setPicked((p) => (p.includes(i) ? p.filter((x) => x !== i) : [...p, i]));

  return (
    <section className="review-part">
      <h2>{part.label}</h2>
      <ul className="review-entries">
        {items.map((item, i) => {
          const title = typeof item === "object" && item ? String(item.name ?? `${part.label} ${i + 1}`) : String(item);
          return (
            <li key={i} className={picked.includes(i) ? "picked" : undefined}>
              <div className="review-entry-head">
                <label className="check-row" title="Pick to rewrite">
                  <input type="checkbox" checked={picked.includes(i)} onChange={() => toggle(i)} disabled={busy} />
                  <strong className="pick-name">{title}</strong>
                </label>
                <span className="review-entry-actions">
                  <button className="btn btn-quiet small" onClick={() => setOpen(open === i ? null : i)}>
                    {open === i ? "Close" : "Edit"}
                  </button>
                  {part.can_add && items.length > Math.max(1, part.min_items) && (
                    <button
                      className="btn btn-quiet btn-danger small"
                      disabled={busy || dirty}
                      title={dirty ? "Save or undo your edits first" : undefined}
                      onClick={() => act(async () => onState(await review.remove(worldId, part.key, i)))}
                    >
                      Remove
                    </button>
                  )}
                </span>
              </div>
              {open !== i && typeof item === "object" && blurb(item) && <p className="muted review-blurb">{blurb(item)}</p>}
              {open === i && (
                <ValueEditor
                  name={title}
                  value={item}
                  schema={itemSchema}
                  defs={defs}
                  onChange={(v) => change({ ...draft, [listKey]: items.map((x, j) => (j === i ? (v as Record<string, Json>) : x)) })}
                />
              )}
            </li>
          );
        })}
      </ul>
      {saveBar}
      <div className="review-tools">
        <div className="field">
          <label>Rewrite {picked.length ? `the ${picked.length} picked` : "picked entries"}</label>
          <div className="review-inline">
            <input
              type="text"
              value={rewriteText}
              placeholder="Optional: what to change, e.g. 'make them seafarers'"
              onChange={(e) => setRewriteText(e.target.value)}
            />
            <button
              className="btn"
              disabled={busy || dirty || picked.length === 0}
              title={dirty ? "Save or undo your edits first" : picked.length ? undefined : "Tick the entries to rewrite"}
              onClick={() => act(async () => onJob((await review.rewrite(worldId, part.key, picked, rewriteText)).job_id))}
            >
              Rewrite
            </button>
          </div>
        </div>
        {part.can_add && (
          <div className="field">
            <label>Add one</label>
            <div className="review-inline">
              <input type="text" value={addText} placeholder="Describe it, e.g. 'a desert people who ride giant beetles'" onChange={(e) => setAddText(e.target.value)} />
              <button
                className="btn"
                disabled={busy || dirty || !addText.trim()}
                onClick={() =>
                  act(async () => {
                    onJob((await review.add(worldId, part.key, addText)).job_id);
                    setAddText("");
                  })
                }
              >
                Add
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function WorldReview({ worldId, onFinished }: { worldId: string; onFinished: () => void }) {
  const [state, setState] = useState<ReviewState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [redoText, setRedoText] = useState("");
  const [back, setBack] = useState<string | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);

  const finished = useRef(onFinished);
  finished.current = onFinished;
  const load = useCallback(async () => {
    try {
      const w = await api.world(worldId);
      if (w.status !== "review") return finished.current();
      setState(await review.get(worldId));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [worldId]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (state?.map) api.entities(worldId).then(setEntities).catch(() => undefined);
  }, [state?.map, worldId]);

  const { job } = useJob(jobId, (j) => {
    setJobId(null);
    if (j.status === "failed") setError(j.error ?? "The model stopped");
    load();
  });
  const busy = !!jobId;

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  if (!state) return <div className="page muted">{error ?? "Opening the review…"}</div>;
  const working = job?.steps.find((s) => s.status === "running")?.label;

  return (
    <div className="page">
      <div className="wide review-layout">
        <aside className="chronicle review-steps">
          <h2>Creating your world</h2>
          <ol>
            {state.steps.map((s) => (
              <li key={s.key} data-status={s.state === "done" ? "done" : s.state === "current" ? "running" : "pending"}>
                {s.state === "done" && !busy ? (
                  <button className="link-btn" onClick={() => setBack(s.key)} title="Go back to this step">
                    {s.label}
                  </button>
                ) : (
                  <span>{s.label}</span>
                )}
              </li>
            ))}
            <li data-status="pending">
              <span>Lore codex</span>
            </li>
          </ol>
          <p className="muted small">Click a finished step to go back to it.</p>
        </aside>

        <div className="review-main">
          <p className="muted small">
            Step {state.index + 1} of {state.total}
          </p>
          <h1>{state.label}</h1>
          <p className="lede">
            {state.map
              ? "Here's your map. Re-roll it for a new layout of the same places, or paint it with the editor's tools."
              : "Look it over. Edit anything, rewrite the entries you tick, or have the whole step made again. Continue when you're happy."}
          </p>
          {back && (
            <div className="panel review-back">
              <p>
                Go back to <strong>{state.steps.find((s) => s.key === back)?.label}</strong>? The steps after it may not fit what you change there.
              </p>
              <div className="review-inline">
                <button className="btn" onClick={() => act(async () => (setState(await review.back(worldId, back, false)), setBack(null)))}>
                  Go back, keep later steps
                </button>
                <button className="btn" onClick={() => act(async () => (setState(await review.back(worldId, back, true)), setBack(null)))}>
                  Go back, redo later steps
                </button>
                <button className="btn btn-quiet" onClick={() => setBack(null)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
          {error && <div className="error">{error}</div>}
          {busy && <div className="panel review-working">{working ?? "The model is working"}… this can take a minute or two.</div>}

          {state.map ? (
            <section className="review-part">
              <div className="review-inline">
                <button className="btn" disabled={busy} onClick={() => act(async () => setState(await review.rerollMap(worldId)))}>
                  Re-roll map
                </button>
              </div>
              <MapEditor key={state.index + ":" + state.guidance} worldId={worldId} entities={entities} onChanged={() => undefined} />
            </section>
          ) : (
            <>
            {state.census && (
              <details className="panel review-checks" open={state.census.continents[0]?.short.length > 0}>
                <summary>
                  <strong>World census</strong>{" "}
                  <span className="muted small">
                    {state.census.continents[0]?.short.length ? "some things are short of the world size's targets" : "everything so far meets the world size's targets"}
                  </span>
                </summary>
                <CensusTable data={state.census} />
              </details>
            )}
            {state.balance && (
              <section className="panel review-checks">
                <h3>{state.balance.ok ? "The simulated fights pass" : "The simulated fights miss the targets"}</h3>
                <p className="muted small">
                  The game played fights for every kind of hero at ranks 1, 5 and 10 and against a lone boss with these numbers.
                  {state.balance.rounds > 0 && ` The model revised them ${state.balance.rounds} time${state.balance.rounds > 1 ? "s" : ""}.`}
                  {!state.balance.ok && " If you continue like this, the world uses the standard numbers and the codex says why."}
                </p>
                {state.balance.failures.length > 0 && (
                  <ul className="small">{state.balance.failures.map((f, i) => <li key={i}>{f}</li>)}</ul>
                )}
                {state.balance.notes.length > 0 && (
                  <>
                    <p className="small"><strong>Reset to the standard value:</strong></p>
                    <ul className="small">{state.balance.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
                  </>
                )}
                {state.balance.opinion && (
                  <p className="small">
                    <strong>Second opinion ({state.balance.opinion.verdict}{state.balance.opinion.kept ? ", changes kept" : ""}):</strong>{" "}
                    {state.balance.opinion.notes}
                  </p>
                )}
              </section>
            )}
            {state.checks && (
              <section className="panel review-checks">
                <h3>What the game makes of them</h3>
                <p className="muted small">The game writes each status's rules from its parts and sizes how much a card or foe applies.</p>
                <ul>
                  {state.checks.kept.map((k) => (
                    <li key={k.name}>
                      <strong>{k.name}</strong> <span className="muted">(in place of {k.like})</span>: {k.text}
                    </li>
                  ))}
                </ul>
                {state.checks.notes.length > 0 && (
                  <>
                    <p className="small"><strong>Left out or changed by the checks:</strong></p>
                    <ul className="small">
                      {state.checks.notes.map((n, i) => <li key={i}>{n}</li>)}
                    </ul>
                  </>
                )}
              </section>
            )}
            {state.parts.map((p) => (
              <PartView key={p.key} worldId={worldId} part={p} busy={busy} onState={setState} onJob={setJobId} onError={setError} />
            ))}
            </>
          )}

          {!state.map && (
            <section className="review-part">
              <h2>Make the whole step again</h2>
              <div className="review-inline">
                <input
                  type="text"
                  value={redoText}
                  placeholder={state.guidance || "Optional: what you want different, e.g. 'darker, fewer gods'"}
                  onChange={(e) => setRedoText(e.target.value)}
                />
                <button className="btn" disabled={busy} onClick={() => act(async () => setJobId((await review.redo(worldId, redoText)).job_id))}>
                  Redo step
                </button>
              </div>
              {state.guidance && <p className="muted small">Last asked for: "{state.guidance}"</p>}
            </section>
          )}

          <div className="review-go">
            <button className="btn btn-primary" disabled={busy} onClick={() => act(async () => setJobId((await review.go(worldId)).job_id))}>
              Continue
            </button>
            <button className="btn btn-quiet" disabled={busy} onClick={() => act(async () => setJobId((await review.go(worldId, true)).job_id))}>
              Stop reviewing and finish on its own
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
