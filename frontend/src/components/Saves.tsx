// Save slots and rewind. Every load autosaves the present first, so nothing here is final
// except deleting a save.
import { useEffect, useState, type FormEvent } from "react";
import { api, type PlayState, type SaveSlot } from "../api";

export function when(seconds: number): string {
  const ago = Date.now() / 1000 - seconds;
  if (ago < 60) return "just now";
  if (ago < 3600) return `${Math.floor(ago / 60)} min ago`;
  const d = new Date(seconds * 1000);
  const today = new Date().toDateString() === d.toDateString();
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return today ? `today at ${time}` : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} at ${time}`;
}

function where(s: SaveSlot): string {
  const bits = [`Day ${s.day}`];
  if (s.place) bits.push(s.place);
  if (s.character) bits.push(`${s.character.name}, level ${s.character.level}, ${s.character.hp}/${s.character.max_hp} HP`);
  if (s.in_combat) bits.push("in a fight");
  return bits.join(", ");
}

export function SavesView({
  worldId,
  onLoaded,
  onClose,
}: {
  worldId: string;
  onLoaded: (state: PlayState, slot: SaveSlot) => void;
  onClose: () => void;
}) {
  const [list, setList] = useState<SaveSlot[] | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  useEffect(() => {
    api.saves(worldId).then(setList).catch((e) => setError(e.message));
  }, [worldId]);

  const attempt = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const save = (e: FormEvent) => {
    e.preventDefault();
    attempt("save", async () => {
      const made = await api.saveGame(worldId, name);
      setName("");
      setList(await api.saves(worldId));
      setNotice(`Saved as “${made.name}”.`);
    });
  };
  const load = (s: SaveSlot) =>
    attempt(s.id, async () => {
      const done = await api.loadSave(worldId, s.id);
      setList(done.saves);
      onLoaded(done.state, done.loaded);
    });
  const remove = (s: SaveSlot) =>
    attempt(s.id, async () => {
      await api.deleteSave(worldId, s.id);
      setConfirmDelete(null);
      setList((l) => l?.filter((x) => x.id !== s.id) ?? null);
    });
  const keep = (s: SaveSlot) =>
    attempt(s.id, async () => {
      await api.renameSave(worldId, s.id, s.name.startsWith("“") ? `Before ${s.name}` : s.name);
      setList(await api.saves(worldId));
      setNotice("Kept. It's now one of your saves and won't be replaced.");
    });

  const manual = list?.filter((s) => s.kind === "manual") ?? [];
  const autos = list?.filter((s) => s.kind === "auto") ?? [];

  return (
    <div className="gear-view saves-view">
      <header className="gear-head">
        <div>
          <h2>Saves</h2>
          <p className="muted">Loading puts the whole world back: the story, your party, the codex and how people see you.</p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>

      <form className="save-new" onSubmit={save}>
        <label htmlFor="save-name" className="sr-only">
          Name this save
        </label>
        <input id="save-name" value={name} maxLength={60} placeholder="Name this save (optional)" onChange={(e) => setName(e.target.value)} />
        <button className="btn btn-primary" disabled={!!busy}>
          {busy === "save" ? "Saving…" : "Save the game"}
        </button>
      </form>
      {error && <div className="error">{error}</div>}
      {notice && <p className="notice">{notice}</p>}
      {!list && !error && <p className="muted">Finding your saves…</p>}

      {list && (
        <>
          <section>
            <h3>Your saves</h3>
            {manual.length === 0 && <p className="muted small">None yet. Save before something risky, so you can come back to it.</p>}
            <ul className="save-list">
              {manual.map((s) => (
                <li key={s.id}>
                  <div className="save-main">
                    <span className="save-name">{s.name}</span>
                    <span className="small muted">{where(s)}</span>
                    {s.scene && <p className="save-scene">{s.scene}</p>}
                    <span className="small muted">Saved {when(s.created_at)}</span>
                  </div>
                  <div className="save-actions">
                    <button className="btn" disabled={!!busy} onClick={() => load(s)}>
                      {busy === s.id ? "Loading…" : "Load"}
                    </button>
                    {confirmDelete === s.id ? (
                      <>
                        <button className="btn btn-danger" disabled={!!busy} onClick={() => remove(s)}>
                          Delete for good
                        </button>
                        <button className="btn btn-quiet" onClick={() => setConfirmDelete(null)}>
                          Keep it
                        </button>
                      </>
                    ) : (
                      <button className="btn btn-quiet" disabled={!!busy} onClick={() => setConfirmDelete(s.id)}>
                        Delete
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>

          <section>
            <h3>Rewind</h3>
            <p className="muted small">
              The game saves itself just before each thing you do. Rewind to undo that action and everything after it. Your
              current game is saved first, so you can come back.
            </p>
            {autos.length === 0 && <p className="muted small">Nothing to rewind yet.</p>}
            <ol className="rewind-list">
              {autos.map((s) => (
                <li key={s.id}>
                  <div className="save-main">
                    <span className="save-name">{s.name.startsWith("“") ? `Before ${s.name}` : s.name}</span>
                    <span className="small muted">
                      {where(s)}, {when(s.created_at)}
                    </span>
                  </div>
                  <div className="save-actions">
                    <button className="btn" disabled={!!busy} onClick={() => load(s)}>
                      {busy === s.id ? "Rewinding…" : "Rewind to here"}
                    </button>
                    <button className="btn btn-quiet" disabled={!!busy} onClick={() => keep(s)} title="Keep this moment as one of your saves">
                      Keep
                    </button>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </div>
  );
}
