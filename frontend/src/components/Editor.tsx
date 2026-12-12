// The world editor: change anything in the world with fields, paint the map, ask the world
// builder for a new version of one piece, fix broken links, and export or import worlds.
import { useCallback, useEffect, useMemo, useState } from "react";
import { AbilityBook } from "./AbilityBook";
import {
  api,
  type WorldSkill,
  editor,
  type EditorField,
  type EditorSchema,
  type EditRecord,
  type Entity,
  type Hex,
  type LinkIssue,
  type WorldMap,
  type FogSharing,
  type WorldPace,
  type WorldSettings,
} from "../api";
import { HexMap, TERRAIN_COLORS, TERRAIN_NAMES } from "./HexMap";

type Section = "things" | "map" | "links" | "world";

const KIND_LABEL: Record<string, string> = {
  region: "Regions",
  settlement: "Towns",
  poi: "Places",
  faction: "Factions",
  npc: "People",
  race: "Peoples",
  class: "Classes",
  subclass: "Subclasses",
  deity: "Gods",
};
const ONE: Record<string, string> = {
  region: "region",
  settlement: "town",
  poi: "place",
  faction: "faction",
  npc: "person",
  race: "people",
  class: "class",
  subclass: "subclass",
  deity: "god",
};
const PLACED = new Set(["settlement", "poi"]);

function when(t: number) {
  const d = new Date(t * 1000);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function Editor({ worldId, sub }: { worldId: string; sub?: string }) {
  const section = (["things", "map", "links", "world"].includes(sub ?? "") ? sub : "things") as Section;
  const [schema, setSchema] = useState<EditorSchema | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => api.entities(worldId).then(setEntities).catch((e) => setError(e.message)), [worldId]);
  useEffect(() => {
    editor.schema().then(setSchema).catch((e) => setError(e.message));
    reload();
  }, [reload]);

  return (
    <div className="editor">
      <nav className="editor-nav" aria-label="Editor">
        {(
          [
            ["things", "People and places"],
            ["map", "Map"],
            ["links", "Check links"],
            ["world", "World settings"],
          ] as [Section, string][]
        ).map(([s, label]) => (
          <a key={s} href={`#/world/${worldId}/edit/${s}`} aria-current={section === s ? "page" : undefined}>
            {label}
          </a>
        ))}
      </nav>
      {error && <div className="error">{error}</div>}
      {schema && section === "things" && <Things worldId={worldId} schema={schema} entities={entities} onChanged={reload} />}
      {schema && section === "map" && <MapEditor worldId={worldId} entities={entities} onChanged={reload} />}
      {section === "links" && <Links worldId={worldId} onChanged={reload} />}
      {section === "world" && <WorldPanel worldId={worldId} onChanged={reload} />}
    </div>
  );
}

// ---- people and places ------------------------------------------------------

function Things({
  worldId,
  schema,
  entities,
  onChanged,
}: {
  worldId: string;
  schema: EditorSchema;
  entities: Entity[];
  onChanged: () => void;
}) {
  const [kind, setKind] = useState("settlement");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const list = entities
    .filter((e) => e.kind === kind && e.name.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => a.name.localeCompare(b.name));
  const current = entities.find((e) => e.id === selected) ?? null;

  return (
    <div className="editor-things">
      <aside className="editor-list">
        <div className="kind-tabs" role="tablist">
          {schema.kinds.map((k) => (
            <button
              key={k}
              role="tab"
              aria-selected={k === kind}
              className={k === kind ? "on" : ""}
              onClick={() => {
                setKind(k);
                setSelected(null);
                setCreating(false);
              }}
            >
              {KIND_LABEL[k] ?? k}
            </button>
          ))}
        </div>
        <input
          type="search"
          className="editor-search"
          placeholder={`Find a ${ONE[kind]}`}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label={`Find a ${ONE[kind]}`}
        />
        <ul>
          {list.map((e) => (
            <li key={e.id}>
              <button
                className={e.id === selected ? "on" : ""}
                onClick={() => {
                  setSelected(e.id);
                  setCreating(false);
                }}
              >
                {e.name}
                {(e.data.status === "dead" || e.data.status === "ruined") && <span className="muted small"> ({String(e.data.status)})</span>}
              </button>
            </li>
          ))}
        </ul>
        {PLACED.has(kind) ? (
          <p className="muted small">
            Add {KIND_LABEL[kind].toLowerCase()} on the <a href={`#/world/${worldId}/edit/map`}>map</a>, so they have a spot.
          </p>
        ) : (
          <button
            className="btn"
            onClick={() => {
              setCreating(true);
              setSelected(null);
            }}
          >
            New {ONE[kind]}
          </button>
        )}
      </aside>
      <section className="editor-form-pane">
        {creating && (
          <EntityForm
            key={`new-${kind}`}
            worldId={worldId}
            kind={kind}
            fields={schema.fields[kind]}
            entity={null}
            entities={entities}
            onSaved={(e) => {
              setCreating(false);
              setSelected(e.id);
              onChanged();
            }}
            onDeleted={() => undefined}
          />
        )}
        {!creating && current && (
          <EntityForm
            key={current.id + JSON.stringify(current.data).length}
            worldId={worldId}
            kind={kind}
            fields={schema.fields[kind]}
            entity={current}
            entities={entities}
            onSaved={() => onChanged()}
            onDeleted={() => {
              setSelected(null);
              onChanged();
            }}
          />
        )}
        {!creating && !current && (
          <div className="editor-empty">
            <h2>Change anything in your world</h2>
            <p className="muted">
              Pick a {ONE[kind]} from the list to edit it. Every change is kept in its history, so you can undo it later. The codex
              follows your edits, except for entries you wrote yourself.
            </p>
            <p className="muted">
              Want to start over with only some of it? <a href={`#/rebuild/${worldId}`}>Rebuild this world</a>: keep the parts you choose
              and have the rest made again, in a new world.
            </p>
          </div>
        )}
      </section>
    </div>
  );
}

type Form = Record<string, unknown>;

function formOf(fields: EditorField[], entity: Entity | null): Form {
  const out: Form = {};
  for (const f of fields) {
    if (f.key === "name") out.name = entity?.name ?? "";
    else if (f.key === "status") out.status = (entity?.data.status as string) ?? "alive";
    else out[f.key] = entity ? entity.data[f.key] : f.type === "list" || f.type === "refs" || f.type === "objects" ? [] : f.type === "bool" ? false : f.type === "int" ? f.min ?? 1 : f.type === "select" ? f.options?.[0] : f.type === "ref" ? null : "";
  }
  return out;
}

function EntityForm({
  worldId,
  kind,
  fields,
  entity,
  entities,
  onSaved,
  onDeleted,
}: {
  worldId: string;
  kind: string;
  fields: EditorField[];
  entity: Entity | null;
  entities: Entity[];
  onSaved: (e: Entity) => void;
  onDeleted: () => void;
}) {
  const [form, setForm] = useState<Form>(() => formOf(fields, entity));
  const [dirty, setDirty] = useState(false);
  const [draft, setDraft] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [guidance, setGuidance] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [history, setHistory] = useState<EditRecord[]>([]);
  const loadHistory = useCallback(() => {
    if (entity) editor.history(worldId, entity.id).then(setHistory).catch(() => undefined);
  }, [worldId, entity]);
  useEffect(loadHistory, [loadHistory]);

  const set = (key: string, v: unknown) => {
    setForm((f) => ({ ...f, [key]: v }));
    setDirty(true);
  };
  const act = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const save = () =>
    act("save", async () => {
      const saved = entity ? await editor.update(worldId, entity.id, form) : await editor.create(worldId, kind, form);
      setDirty(false);
      setDraft(false);
      onSaved(saved);
      loadHistory();
    });
  const regenerate = () =>
    act("regen", async () => {
      const d = await editor.regenerate(worldId, entity!.id, guidance);
      setForm({ ...form, ...d.form });
      setDirty(true);
      setDraft(true);
    });

  return (
    <div className="entity-form">
      <header className="gear-head">
        <div>
          <span className="kind">{ONE[kind]}</span>
          <h2>{entity ? entity.name : `A new ${ONE[kind]}`}</h2>
        </div>
      </header>

      {entity && (
        <details className="regen" open={draft || undefined}>
          <summary>Ask the world builder for a new version</summary>
          <p className="muted small">
            Uses the world-building model, so the first draft can take a minute while it loads. Nothing is saved until you press Save.
          </p>
          <div className="regen-row">
            <input
              type="text"
              value={guidance}
              maxLength={600}
              onChange={(e) => setGuidance(e.target.value)}
              placeholder="What to change, e.g. make them a retired smuggler"
              aria-label="What to change"
            />
            <button className="btn" onClick={regenerate} disabled={!!busy}>
              {busy === "regen" ? "Writing a draft…" : "Write a draft"}
            </button>
          </div>
        </details>
      )}
      {draft && (
        <p className="draft-note">
          This is a draft from the world builder. Save it to keep it, or{" "}
          <button
            className="link-btn"
            onClick={() => {
              setForm(formOf(fields, entity));
              setDraft(false);
              setDirty(false);
            }}
          >
            discard it
          </button>
          .
        </p>
      )}

      <div className="form-grid">
        {fields.map((f) => (
          <FieldInput key={f.key} field={f} value={form[f.key]} entities={entities} onChange={(v) => set(f.key, v)} />
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      <div className="form-actions">
        <button className="btn btn-primary" onClick={save} disabled={!!busy || (!dirty && !!entity)}>
          {busy === "save" ? "Saving…" : entity ? "Save changes" : `Add ${ONE[kind]}`}
        </button>
        {entity && dirty && (
          <button
            className="btn btn-quiet"
            onClick={() => {
              setForm(formOf(fields, entity));
              setDirty(false);
              setDraft(false);
            }}
          >
            Discard changes
          </button>
        )}
        {entity && (
          <button
            className="btn btn-quiet btn-danger"
            disabled={!!busy}
            onClick={() =>
              confirmDelete
                ? act("delete", async () => {
                    await editor.remove(worldId, entity.id);
                    onDeleted();
                  })
                : setConfirmDelete(true)
            }
            onBlur={() => setConfirmDelete(false)}
          >
            {confirmDelete ? `Remove ${entity.name}? Click again` : `Remove this ${ONE[kind]}`}
          </button>
        )}
      </div>
      {entity && kind === "class" && (
        <section className="edit-history">
          <h3>Spells and abilities</h3>
          <AbilityBook worldId={worldId} classId={entity.id} />
        </section>
      )}
      {entity && history.length > 0 && (
        <section className="edit-history">
          <h3>History</h3>
          <HistoryList worldId={worldId} items={history} onUndone={() => onSaved(entity)} />
        </section>
      )}
    </div>
  );
}

function FieldInput({
  field: f,
  value,
  entities,
  onChange,
}: {
  field: EditorField;
  value: unknown;
  entities: Entity[];
  onChange: (v: unknown) => void;
}) {
  const id = `f-${f.key}`;
  const options = useMemo(
    () => (f.ref ? entities.filter((e) => e.kind === f.ref).sort((a, b) => a.name.localeCompare(b.name)) : []),
    [entities, f.ref],
  );
  const wide = f.type === "long" || f.type === "objects" || f.type === "list" || f.type === "refs";
  let input: React.ReactNode;
  switch (f.type) {
    case "long":
      input = <textarea id={id} value={(value as string) ?? ""} maxLength={f.max} onChange={(e) => onChange(e.target.value)} />;
      break;
    case "int":
      input = (
        <input id={id} type="number" min={f.min} max={f.max} value={(value as number) ?? ""} onChange={(e) => onChange(Number(e.target.value))} />
      );
      break;
    case "bool":
      return (
        <label className="check-row form-bool">
          <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
          <span>{f.label}</span>
        </label>
      );
    case "select":
      input = (
        <select id={id} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}>
          {f.options!.map((o) => (
            <option key={o} value={o}>
              {o.replace(/_/g, " ")}
            </option>
          ))}
        </select>
      );
      break;
    case "ref":
      input = (
        <select id={id} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          {!f.required && <option value="">None</option>}
          {f.required && !value && <option value="">Pick one</option>}
          {value && !options.some((o) => o.id === value) ? <option value={value as string}>Missing ({String(value)})</option> : null}
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </select>
      );
      break;
    case "refs": {
      const chosen = (value as string[]) ?? [];
      input = (
        <div className="chips" id={id}>
          {options.map((o) => (
            <label key={o.id} className={`chip${chosen.includes(o.id) ? " on" : ""}`}>
              <input
                type="checkbox"
                checked={chosen.includes(o.id)}
                onChange={(e) => onChange(e.target.checked ? [...chosen, o.id] : chosen.filter((x) => x !== o.id))}
              />
              {o.name}
            </label>
          ))}
        </div>
      );
      break;
    }
    case "list": {
      const items = (value as string[]) ?? [];
      input = (
        <div className="list-input" id={id}>
          {items.map((it, i) => (
            <div key={i} className="list-row">
              <input
                type="text"
                value={it}
                maxLength={f.max}
                aria-label={`${f.label} ${i + 1}`}
                onChange={(e) => onChange(items.map((x, j) => (j === i ? e.target.value : x)))}
              />
              <button className="btn btn-quiet" onClick={() => onChange(items.filter((_, j) => j !== i))} aria-label={`Remove ${it || "this line"}`}>
                Remove
              </button>
            </div>
          ))}
          {items.length < (f.max_items ?? 10) && (
            <button className="btn btn-quiet" onClick={() => onChange([...items, ""])}>
              Add a line
            </button>
          )}
        </div>
      );
      break;
    }
    case "objects": {
      const items = (value as Record<string, unknown>[]) ?? [];
      input = (
        <div className="objects-input" id={id}>
          {items.map((it, i) => (
            <fieldset key={i} className="object-card">
              {f.item!.map((sub) => (
                <FieldInput
                  key={sub.key}
                  field={sub}
                  value={it[sub.key]}
                  entities={entities}
                  onChange={(v) => onChange(items.map((x, j) => (j === i ? { ...x, [sub.key]: v } : x)))}
                />
              ))}
              <button className="btn btn-quiet" onClick={() => onChange(items.filter((_, j) => j !== i))}>
                Remove
              </button>
            </fieldset>
          ))}
          {items.length < (f.max_items ?? 6) && (
            <button
              className="btn btn-quiet"
              onClick={() =>
                onChange([...items, Object.fromEntries(f.item!.map((s) => [s.key, s.type === "bool" ? false : s.type === "select" ? s.options![0] : ""]))])
              }
            >
              Add one
            </button>
          )}
        </div>
      );
      break;
    }
    default:
      input = <input id={id} type="text" value={(value as string) ?? ""} maxLength={f.max} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <div className={`field${wide ? " span-all" : ""}`}>
      <label htmlFor={id}>{f.label}</label>
      {input}
    </div>
  );
}

function HistoryList({ worldId, items, onUndone }: { worldId: string; items: EditRecord[]; onUndone: () => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      {error && <div className="error">{error}</div>}
      <ul className="history-list">
        {items.map((h) => (
          <li key={h.id}>
            <span>{h.label}</span>
            <span className="muted small">{when(h.saved_at)}</span>
            <button
              className="btn btn-quiet"
              disabled={busy !== null}
              onClick={async () => {
                setBusy(h.id);
                setError(null);
                try {
                  await editor.undo(worldId, h.id);
                  onUndone();
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(null);
                }
              }}
            >
              {busy === h.id ? "Undoing…" : "Undo"}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

// ---- the map ------------------------------------------------------------------

type Tool = "terrain" | "region" | "move" | "add" | "road";
const PAINTABLE = Object.keys(TERRAIN_NAMES);

export function MapEditor({ worldId, entities, onChanged }: { worldId: string; entities: Entity[]; onChanged: () => void }) {
  const [map, setMap] = useState<WorldMap | null>(null);
  const [tool, setTool] = useState<Tool>("terrain");
  const [terrain, setTerrain] = useState("forest");
  const [regionId, setRegionId] = useState<string>("");
  const [brush, setBrush] = useState(0);
  const [moving, setMoving] = useState<string | null>(null);
  const [roadFrom, setRoadFrom] = useState<string | null>(null);
  const [place, setPlace] = useState({ kind: "settlement" as "settlement" | "poi", name: "", type: "village" });
  const [selected, setSelected] = useState<[number, number] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<EditRecord[]>([]);
  const regions = entities.filter((e) => e.kind === "region");

  const load = useCallback(() => {
    api.map(worldId).then(setMap).catch((e) => setError(e.message));
    editor.history(worldId, "map").then(setHistory).catch(() => undefined);
  }, [worldId]);
  useEffect(load, [load]);
  useEffect(() => {
    if (!regionId && regions[0]) setRegionId(regions[0].id);
  }, [regions, regionId]);

  const run = async (fn: () => Promise<string | void>) => {
    setError(null);
    try {
      const msg = await fn();
      setNote(msg || null);
      load();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const onHex = (h: Hex | null) => {
    if (!h) return;
    const hex: [number, number] = [h.col, h.row];
    setSelected(hex);
    if (tool === "terrain") run(async () => void (await editor.paint(worldId, hex, brush, terrain)));
    else if (tool === "region" && regionId) run(async () => void (await editor.paint(worldId, hex, brush, undefined, regionId)));
    else if (tool === "move") {
      if (!moving) {
        if (h.feature_id) {
          setMoving(h.feature_id);
          setNote(`Now click where ${map?.features[h.feature_id]?.name ?? "it"} should go.`);
        } else setNote("Click a town or place first.");
      } else {
        const id = moving;
        setMoving(null);
        run(async () => {
          await editor.move(worldId, id, hex);
          return `Moved ${map?.features[id]?.name ?? "it"}.`;
        });
      }
    } else if (tool === "add") {
      if (!place.name.trim()) return setNote("Give the new place a name first.");
      run(async () => {
        const r = await editor.place(worldId, place.kind, place.name.trim(), place.type, hex);
        setPlace({ ...place, name: "" });
        return `Added ${r.entity.name}. Fill in its details under People and places.`;
      });
    } else if (tool === "road") {
      if (!h.feature_id) return setNote("Roads run between towns and places: click one.");
      if (!roadFrom) {
        setRoadFrom(h.feature_id);
        setNote(`From ${map?.features[h.feature_id]?.name}. Now click where the road goes.`);
      } else {
        const from = roadFrom;
        setRoadFrom(null);
        run(async () => {
          await editor.addRoad(worldId, from, h.feature_id!);
          return "Road built.";
        });
      }
    }
  };

  const tools: [Tool, string][] = [
    ["terrain", "Paint land"],
    ["region", "Paint regions"],
    ["move", "Move a place"],
    ["add", "Add a place"],
    ["road", "Build a road"],
  ];
  const hint: Record<Tool, string> = {
    terrain: "Click the map to paint. Towns and places always stay on dry land.",
    region: "Click land to make it part of a region.",
    move: "Click a town or place, then click where it should go.",
    add: "Name it, pick its kind, then click an empty spot of land.",
    road: "Click one town or place, then another. The road finds its own way over land.",
  };

  return (
    <div className="map-layout editor-map">
      <div className="map-pane">
        {map ? (
          <HexMap map={map} showAll selected={selected} onSelect={onHex} />
        ) : (
          <p className="muted">Unrolling the map…</p>
        )}
      </div>
      <aside className="sidebar map-tools">
        <div className="tool-tabs" role="radiogroup" aria-label="Tool">
          {tools.map(([t, label]) => (
            <button
              key={t}
              role="radio"
              aria-checked={tool === t}
              className={tool === t ? "on" : ""}
              onClick={() => {
                setTool(t);
                setMoving(null);
                setRoadFrom(null);
                setNote(null);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <p className="muted small">{hint[tool]}</p>
        {tool === "terrain" && (
          <div className="swatches" role="radiogroup" aria-label="Terrain">
            {PAINTABLE.map((t) => (
              <button key={t} role="radio" aria-checked={terrain === t} className={`swatch${terrain === t ? " on" : ""}`} style={{ borderLeftColor: TERRAIN_COLORS[t] }} onClick={() => setTerrain(t)}>
                {TERRAIN_NAMES[t]}
              </button>
            ))}
          </div>
        )}
        {tool === "region" && (
          <div className="field">
            <label htmlFor="paint-region">Region</label>
            <select id="paint-region" value={regionId} onChange={(e) => setRegionId(e.target.value)}>
              {regions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          </div>
        )}
        {(tool === "terrain" || tool === "region") && (
          <div className="field">
            <label htmlFor="brush">Brush</label>
            <select id="brush" value={brush} onChange={(e) => setBrush(Number(e.target.value))}>
              <option value={0}>One hex</option>
              <option value={1}>Small (7 hexes)</option>
              <option value={2}>Large (19 hexes)</option>
            </select>
          </div>
        )}
        {tool === "add" && (
          <div className="add-place">
            <div className="field">
              <label htmlFor="place-name">Name</label>
              <input id="place-name" type="text" maxLength={80} value={place.name} onChange={(e) => setPlace({ ...place, name: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="place-kind">Kind</label>
              <select
                id="place-kind"
                value={`${place.kind}:${place.type}`}
                onChange={(e) => {
                  const [k, t] = e.target.value.split(":");
                  setPlace({ ...place, kind: k as "settlement" | "poi", type: t });
                }}
              >
                <optgroup label="Towns">
                  {["hamlet", "village", "town", "city", "fortress", "outpost"].map((t) => (
                    <option key={t} value={`settlement:${t}`}>
                      {t}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Places of interest">
                  {["ruin", "dungeon", "shrine", "cave", "landmark", "lair", "battlefield", "tower"].map((t) => (
                    <option key={t} value={`poi:${t}`}>
                      {t}
                    </option>
                  ))}
                </optgroup>
              </select>
            </div>
          </div>
        )}
        {tool === "road" && map && map.roads.length > 0 && (
          <details className="road-list">
            <summary>Roads ({map.roads.length})</summary>
            <ul>
              {map.roads.map((r, i) => (
                <li key={i}>
                  {map.features[r.from_id]?.name ?? "?"} to {map.features[r.to_id]?.name ?? "?"}
                  <button className="btn btn-quiet" onClick={() => run(async () => void (await editor.removeRoad(worldId, i)))}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </details>
        )}
        {note && <p className="tool-note">{note}</p>}
        {error && <div className="error">{error}</div>}
        {history.length > 0 && (
          <section className="edit-history">
            <h3>Recent map changes</h3>
            <HistoryList worldId={worldId} items={history.slice(0, 8)} onUndone={load} />
          </section>
        )}
      </aside>
    </div>
  );
}

// ---- link checker ---------------------------------------------------------------

function Links({ worldId, onChanged }: { worldId: string; onChanged: () => void }) {
  const [issues, setIssues] = useState<LinkIssue[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    editor.links(worldId).then(setIssues).catch((e) => setError(e.message));
  }, [worldId]);
  const fix = async (i: LinkIssue, choice: number) => {
    setBusy(i.id);
    setError(null);
    try {
      setIssues(await editor.fix(worldId, i.id, choice));
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="editor-page measure">
      <h2>Check links</h2>
      <p className="muted">
        Finds things that point at something that's gone: a person living in a town you removed, a place sitting in the sea, a codex
        entry about someone who no longer exists.
      </p>
      {error && <div className="error">{error}</div>}
      {!issues && <p className="muted">Checking…</p>}
      {issues && issues.length === 0 && <p className="all-clear">Everything links up. Nothing to fix.</p>}
      {issues && issues.length > 0 && (
        <ul className="issue-list">
          {issues.map((i) => (
            <li key={i.id}>
              <div>
                <strong>{i.entity_name}</strong> <span className="muted small">{KIND_LABEL[i.kind] ? ONE[i.kind] : i.kind}</span>
                <p>{i.message}</p>
              </div>
              <div className="issue-fixes">
                {i.fixes.map((f, n) => (
                  <button key={n} className="btn" disabled={busy !== null} onClick={() => fix(i, n)}>
                    {f.label}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---- world settings, export, history ----------------------------------------------

const PACES: [WorldPace, string][] = [
  ["still", "Nothing: the world waits for you"],
  ["slow", "A little"],
  ["normal", "A fair amount"],
  ["fast", "A lot: wars, plagues and feuds come often"],
];

function WorldPanel({ worldId, onChanged }: { worldId: string; onChanged: () => void }) {
  const [settings, setSettings] = useState<WorldSettings | null>(null);
  const [history, setHistory] = useState<EditRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.world(worldId).then((w) => setSettings(w.settings)).catch((e) => setError(e.message));
    editor.history(worldId).then(setHistory).catch(() => undefined);
  }, [worldId]);
  useEffect(load, [load]);
  const change = async (c: { world_pace?: WorldPace; offscreen_fall?: boolean; skill_pace?: number; fog_sharing?: FogSharing }) => {
    setError(null);
    try {
      setSettings(await editor.settings(worldId, c));
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <div className="editor-page measure">
      <h2>World settings</h2>
      {error && <div className="error">{error}</div>}
      {settings && (
        <>
          <div className="field">
            <label htmlFor="pace-edit">How much happens in the world each day</label>
            <select id="pace-edit" value={settings.world_pace ?? "normal"} onChange={(e) => change({ world_pace: e.target.value as WorldPace })}>
              {PACES.map(([v, label]) => (
                <option key={v} value={v}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="fog-edit">Who shares the map a hero uncovers</label>
            <select id="fog-edit" value={settings.fog_sharing ?? "party_guild"} onChange={(e) => change({ fog_sharing: e.target.value as FogSharing })}>
              <option value="party_guild">Their party and guild</option>
              <option value="everyone">Every hero in the world</option>
            </select>
          </div>
          <label className="check-row">
            <input type="checkbox" checked={!!settings.offscreen_fall} onChange={(e) => change({ offscreen_fall: e.target.checked })} />
            <span>
              <strong>Towns can fall and people can die while you're away.</strong> Never where you are, never your companions, and never
              someone whose quest you're on.
            </span>
          </label>
        </>
      )}
      {settings && (
        <div className="field">
          <label htmlFor="skillpace-edit">Skill training speed</label>
          <select id="skillpace-edit" value={settings.skill_pace ?? 1} onChange={(e) => change({ skill_pace: Number(e.target.value) })}>
            <option value={0.5}>Slow (half XP)</option>
            <option value={1}>Normal: level 99 takes about 64 hours</option>
            <option value={2}>Quick (double XP)</option>
            <option value={5}>Very quick (five times)</option>
          </select>
        </div>
      )}
      <SkillNames worldId={worldId} />
      <h3>Share or back up</h3>
      <p className="muted">
        Download the whole world as one file: its map, codex, characters, the story so far and its saves. Import it from the worlds list,
        here or on another computer.
      </p>
      <a className="btn" href={editor.exportUrl(worldId)} download>
        Export this world
      </a>
      {history.length > 0 && (
        <section className="edit-history">
          <h3>All recent edits</h3>
          <HistoryList
            worldId={worldId}
            items={history.slice(0, 20)}
            onUndone={() => {
              load();
              onChanged();
            }}
          />
        </section>
      )}
    </div>
  );
}

/** Rename the world's skills or reword them. What each one does stays the same. */
function SkillNames({ worldId }: { worldId: string }) {
  const [skills, setSkills] = useState<WorldSkill[] | null>(null);
  const [draft, setDraft] = useState<Record<string, { name: string; text: string }>>({});
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .skillNames(worldId)
      .then(setSkills)
      .catch((e) => setError(e.message));
  }, [worldId]);
  if (!skills) return error ? <div className="error">{error}</div> : null;
  const changed = Object.entries(draft).filter(([id, d]) => {
    const s = skills.find((x) => x.id === id);
    return s && d.name.trim() && (d.name !== s.name || d.text !== s.text);
  });
  const save = async () => {
    setError(null);
    try {
      setSkills(await api.renameSkills(worldId, changed.map(([id, d]) => ({ id, name: d.name, text: d.text }))));
      setDraft({});
      setNote("Saved. Everyone sees the new names.");
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <section className="skill-names">
      <h3>Skills</h3>
      <p className="muted small">
        Rename this world's skills to fit it ("Reef-diving" for Fishing). What each one does, where it trains and what it makes stay the
        same.
      </p>
      {error && <div className="error">{error}</div>}
      {note && <p className="notice">{note}</p>}
      <ul className="item-list">
        {skills.map((s) => {
          const d = draft[s.id] ?? { name: s.name, text: s.text };
          const set = (k: "name" | "text", v: string) => {
            setNote(null);
            setDraft((x) => ({ ...x, [s.id]: { ...d, [k]: v } }));
          };
          return (
            <li key={s.id} className="skill-name-row">
              <span className="muted small">{s.group}</span>
              <input aria-label={`Name for ${s.id}`} value={d.name} maxLength={40} onChange={(e) => set("name", e.target.value)} />
              <input aria-label={`What ${s.name} is about`} value={d.text} maxLength={240} onChange={(e) => set("text", e.target.value)} />
            </li>
          );
        })}
      </ul>
      <button className="btn btn-primary" disabled={!changed.length} onClick={save}>
        Save skill names
      </button>
    </section>
  );
}
