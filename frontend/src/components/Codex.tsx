// The lore codex: browse and search, write your own entries, edit any entry (with
// history and undo), and ask the AI for drafts that you accept or discard.
import { useEffect, useMemo, useState } from "react";
import { api, type LoreDraft, type LoreEntry, type LoreRevision } from "../api";
import { Markdown } from "../md";

export const CATEGORY_NAMES: Record<string, string> = {
  world: "The world",
  history: "History",
  legend: "Legends",
  deity: "Gods",
  race: "Peoples",
  class: "Classes",
  region: "Regions",
  faction: "Factions",
  settlement: "Settlements",
  location: "Places",
  npc: "People",
  rumor: "Rumors",
  item: "Items",
  status: "Statuses",
  flora: "Plants",
  fauna: "Animals",
  boss: "Great foes",
  player: "Your notes",
};
const CATEGORY_ORDER = Object.keys(CATEGORY_NAMES);

type Mode =
  | { kind: "view" }
  | { kind: "edit"; title: string; category: string; body: string; fromAi: boolean; isNew: boolean }
  | { kind: "expand" }
  | { kind: "history" };

function sourceNote(e: LoreEntry): string {
  if (e.source === "player") return e.revisions ? "Written by you, edited" : "Written by you";
  if (e.source === "expanded") return "Written with the AI";
  return e.revisions ? "Edited by you" : "";
}

function when(ts: number) {
  return new Date(ts * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function Codex({ worldId }: { worldId: string }) {
  const [entries, setEntries] = useState<LoreEntry[] | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>({ kind: "view" });
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = async (select?: string) => {
    const es = await api.lore(worldId);
    setEntries(es);
    setCurrent((cur) => select ?? cur ?? es.find((e) => e.category === "world")?.id ?? es[0]?.id ?? null);
  };

  useEffect(() => {
    reload().catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const byCat = new Map<string, LoreEntry[]>();
    for (const e of entries ?? []) {
      if (q && !e.title.toLowerCase().includes(q) && !e.body.toLowerCase().includes(q)) continue;
      const list = byCat.get(e.category) ?? [];
      list.push(e);
      byCat.set(e.category, list);
    }
    return [...byCat.entries()].sort((a, b) => {
      const ia = CATEGORY_ORDER.indexOf(a[0]);
      const ib = CATEGORY_ORDER.indexOf(b[0]);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
  }, [entries, query]);

  if (!entries) return <div className="page muted">{error ?? "Opening the codex…"}</div>;
  const entry = entries.find((e) => e.id === current) ?? null;

  const toTop = () => document.querySelector(".page")?.scrollTo({ top: 0 });

  const open = (id: string) => {
    toTop();
    setCurrent(id);
    setMode({ kind: "view" });
    setError(null);
    setNotice(null);
  };

  const startNew = () => {
    setError(null);
    setNotice(null);
    setMode({ kind: "edit", title: "", category: "player", body: "", fromAi: false, isNew: true });
    toTop();
  };

  const done = async (saved: LoreEntry, message: string) => {
    await reload(saved.id);
    setMode({ kind: "view" });
    setNotice(message);
    toTop();
  };

  return (
    <div className="page">
      <div className="wide codex">
        <nav className="codex-index" aria-label="Codex entries">
          <button className="btn btn-primary codex-new" onClick={startNew}>
            Write an entry
          </button>
          <input className="codex-search" type="search" placeholder="Search the codex" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search the codex" />
          {groups.length === 0 && <p className="muted">Nothing matches.</p>}
          {groups.map(([cat, list]) => (
            <div key={cat}>
              <h3>{CATEGORY_NAMES[cat] ?? cat}</h3>
              <ul>
                {list.map((e) => (
                  <li key={e.id}>
                    <button onClick={() => open(e.id)} aria-current={e.id === current && !(mode.kind === "edit" && mode.isNew) ? "true" : undefined}>
                      {e.title}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>

        <div>
          {notice && <p className="status-note" role="status">{notice}</p>}
          {error && <div className="error">{error}</div>}
          {mode.kind === "edit" ? (
            <Editor
              worldId={worldId}
              mode={mode}
              entry={mode.isNew ? null : entry}
              onCancel={() => setMode({ kind: "view" })}
              onSaved={done}
              onError={setError}
            />
          ) : entry ? (
            <article className="entry">
              <div className="kind status-note">{CATEGORY_NAMES[entry.category] ?? entry.category}</div>
              <h2>{entry.title}</h2>
              {sourceNote(entry) && <p className="muted source-note">{sourceNote(entry)}</p>}
              <div className="entry-actions">
                <button className="btn" onClick={() => setMode({ kind: "edit", title: entry.title, category: entry.category, body: entry.body, fromAi: false, isNew: false })}>
                  Edit
                </button>
                <button className="btn" onClick={() => setMode({ kind: "expand" })} aria-expanded={mode.kind === "expand"}>
                  Expand with AI
                </button>
                {entry.revisions > 0 && (
                  <button className="btn btn-quiet" onClick={() => setMode({ kind: "history" })} aria-expanded={mode.kind === "history"}>
                    History ({entry.revisions})
                  </button>
                )}
                {entry.source !== "generated" && !entry.entity_id && (
                  <button
                    className="btn btn-quiet btn-danger"
                    onClick={async () => {
                      if (!window.confirm(`Delete "${entry.title}"?`)) return;
                      try {
                        await api.deleteLore(worldId, entry.id);
                        setCurrent(null);
                        await reload();
                        setNotice(`Deleted "${entry.title}".`);
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    Delete
                  </button>
                )}
              </div>
              {mode.kind === "expand" && (
                <ExpandPanel
                  worldId={worldId}
                  entry={entry}
                  onClose={() => setMode({ kind: "view" })}
                  onAccepted={(saved) => done(saved, "Saved the expanded entry. You can undo it from History.")}
                  onEdit={(draft) => setMode({ kind: "edit", title: entry.title, category: entry.category, body: draft.body, fromAi: true, isNew: false })}
                />
              )}
              {mode.kind === "history" && (
                <HistoryPanel worldId={worldId} entry={entry} onClose={() => setMode({ kind: "view" })} onRestored={(saved) => done(saved, "Restored the earlier version.")} />
              )}
              <Markdown text={entry.body} />
              {entry.how_it_plays && (
                <section className="how-it-plays">
                  <h3>How it plays</h3>
                  {entry.how_it_plays.split("\n").map((line, i) => (
                    <p key={i}>{line}</p>
                  ))}
                </section>
              )}
            </article>
          ) : (
            <p className="muted">Pick an entry, or write a new one.</p>
          )}
        </div>
      </div>
    </div>
  );
}

// ---- editor --------------------------------------------------------------------

function Editor({
  worldId,
  mode,
  entry,
  onCancel,
  onSaved,
  onError,
}: {
  worldId: string;
  mode: Extract<Mode, { kind: "edit" }>;
  entry: LoreEntry | null;
  onCancel: () => void;
  onSaved: (e: LoreEntry, message: string) => void;
  onError: (msg: string | null) => void;
}) {
  const [title, setTitle] = useState(mode.title);
  const [category, setCategory] = useState(mode.category);
  const [body, setBody] = useState(mode.body);
  const [fromAi, setFromAi] = useState(mode.fromAi);
  const [saving, setSaving] = useState(false);
  const [ask, setAsk] = useState("");
  const [drafting, setDrafting] = useState(false);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    onError(null);
    setSaving(true);
    try {
      if (mode.isNew) {
        const saved = await api.addLore(worldId, { title, category, body, from_ai: fromAi });
        onSaved(saved, `Added "${saved.title}" to the codex.`);
      } else {
        const saved = await api.editLore(worldId, entry!.id, { title, category, body, from_ai: fromAi });
        onSaved(saved, "Saved your changes. You can undo them from History.");
      }
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const draft = async () => {
    onError(null);
    setDrafting(true);
    try {
      const d = await api.draftLore(worldId, ask, category);
      setTitle(d.title);
      setBody(d.body);
      setFromAi(true);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setDrafting(false);
    }
  };

  return (
    <form className="form entry-editor" onSubmit={save}>
      <h2>{mode.isNew ? "Write an entry" : `Edit ${entry?.title}`}</h2>
      {mode.isNew && (
        <div className="ai-ask">
          <div className="field">
            <label htmlFor="ask">Ask the AI to write it</label>
            <input
              id="ask"
              type="text"
              value={ask}
              maxLength={1000}
              placeholder="A smugglers' guild that runs the harbor at night"
              onChange={(e) => setAsk(e.target.value)}
            />
            <span className="hint">The AI writes a draft below that fits your world. Change anything before you save.</span>
          </div>
          <button type="button" className="btn" onClick={draft} disabled={drafting || ask.trim().length < 3}>
            {drafting ? "Writing a draft…" : "Write a draft"}
          </button>
          {drafting && <p className="muted">The DM model is writing. This can take a minute.</p>}
        </div>
      )}
      {fromAi && <p className="status-note">This text is an AI draft. It isn't saved until you save it.</p>}
      <div className="field-row">
        <div className="field">
          <label htmlFor="title">Title</label>
          <input id="title" type="text" required maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="category">Section</label>
          <select id="category" value={category} onChange={(e) => setCategory(e.target.value)}>
            {CATEGORY_ORDER.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_NAMES[c]}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor="body">Text</label>
        <textarea id="body" className="lore-body" required value={body} onChange={(e) => setBody(e.target.value)} rows={14} />
        <span className="hint">Leave a blank line between paragraphs. **Bold**, *italic* and lines starting with "- " for lists.</span>
      </div>
      <div className="entry-actions">
        <button className="btn btn-primary" type="submit" disabled={saving || !title.trim() || !body.trim()}>
          {saving ? "Saving…" : mode.isNew ? "Add to codex" : "Save changes"}
        </button>
        <button className="btn btn-quiet" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

// ---- AI expansion ----------------------------------------------------------------

function ExpandPanel({
  worldId,
  entry,
  onClose,
  onAccepted,
  onEdit,
}: {
  worldId: string;
  entry: LoreEntry;
  onClose: () => void;
  onAccepted: (saved: LoreEntry) => void;
  onEdit: (draft: LoreDraft) => void;
}) {
  const [instruction, setInstruction] = useState("");
  const [draft, setDraft] = useState<LoreDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setDraft(await api.expandLore(worldId, entry.id, instruction));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const accept = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      // Expanding keeps the entry's title; "Edit before saving" is the way to rename it.
      onAccepted(await api.editLore(worldId, entry.id, { body: draft.body, from_ai: true }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <section className="panel" aria-label="Expand with AI">
      {!draft ? (
        <>
          <div className="field">
            <label htmlFor="instruction">What should it add?</label>
            <input
              id="instruction"
              type="text"
              maxLength={1000}
              value={instruction}
              placeholder="Optional, e.g. its founding, what travellers notice first, a local rivalry"
              onChange={(e) => setInstruction(e.target.value)}
            />
          </div>
          <div className="entry-actions">
            <button className="btn btn-primary" onClick={run} disabled={busy}>
              {busy ? "Writing a draft…" : "Write a draft"}
            </button>
            <button className="btn btn-quiet" onClick={onClose} disabled={busy}>
              Cancel
            </button>
          </div>
          {busy && <p className="muted">The DM model is writing. This can take a minute.</p>}
        </>
      ) : (
        <>
          <p className="status-note">Draft, not saved yet. Accept it to replace the entry; your current text stays in History.</p>
          <div className="draft">
            <Markdown text={draft.body} />
          </div>
          <div className="entry-actions">
            <button className="btn btn-primary" onClick={accept} disabled={busy}>
              Accept draft
            </button>
            <button className="btn" onClick={() => onEdit(draft)} disabled={busy}>
              Edit before saving
            </button>
            <button className="btn" onClick={run} disabled={busy}>
              {busy ? "Writing…" : "Try again"}
            </button>
            <button className="btn btn-quiet" onClick={onClose} disabled={busy}>
              Discard
            </button>
          </div>
        </>
      )}
      {error && <div className="error">{error}</div>}
    </section>
  );
}

// ---- history ---------------------------------------------------------------------

function HistoryPanel({
  worldId,
  entry,
  onClose,
  onRestored,
}: {
  worldId: string;
  entry: LoreEntry;
  onClose: () => void;
  onRestored: (saved: LoreEntry) => void;
}) {
  const [revs, setRevs] = useState<LoreRevision[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.loreRevisions(worldId, entry.id).then(setRevs).catch((e) => setError(e.message));
  }, [worldId, entry.id, entry.revisions]);

  return (
    <section className="panel" aria-label="Earlier versions">
      <h3>Earlier versions</h3>
      {error && <div className="error">{error}</div>}
      {revs?.map((r) => (
        <details key={r.id} className="revision">
          <summary>
            Saved over on {when(r.saved_at)}
            {r.title !== entry.title ? `, titled "${r.title}"` : ""}
          </summary>
          <Markdown text={r.body} />
          <button
            className="btn"
            onClick={async () => {
              try {
                onRestored(await api.restoreLore(worldId, entry.id, r.id));
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            Restore this version
          </button>
        </details>
      ))}
      <button className="btn btn-quiet" onClick={onClose}>
        Close
      </button>
    </section>
  );
}
