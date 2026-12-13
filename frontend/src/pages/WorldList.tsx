import {Preview} from "../components/Preview";
import { useEffect, useState } from "react";
import { api, editor, type WorldSummary } from "../api";
import { go } from "../router";
import { useIsHost } from "../account";

export function WorldList() {
  const [worlds, setWorlds] = useState<WorldSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isHost = useIsHost();

  const load = () =>
    api
      .worlds()
      .then(setWorlds)
      .catch((e) => setError(e.message));

  useEffect(() => {
    load();
  }, []);

  const remove = async (w: WorldSummary) => {
    if (!window.confirm(`Delete ${w.name}? This can't be undone.`)) return;
    try {
      await api.deleteWorld(w.id);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const [importing, setImporting] = useState(false);
  const importFile = async (file: File | undefined) => {
    if (!file) return;
    setImporting(true);
    setError(null);
    try {
      const { world_id } = await editor.importWorld(file);
      go(`/world/${world_id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="page">
      <div className="measure">
        <h1>Your worlds</h1>
        {isHost && <Preview/>}
        <p className="lede">
          {isHost
            ? "Each world is built by your local model from a few lines of your own. Pick one to explore, or start a new one."
            : "The worlds you've been invited to. Pick one to play."}
        </p>
        {!isHost && (
          <p className="muted">
            Got a code for another world? <a href="#/join">Join it here</a>.
          </p>
        )}
        {isHost && (
        <div className="list-actions">
          <a className="btn btn-primary" href="#/new">
            Create a world
          </a>
          <label className="btn file-btn">
            {importing ? "Importing…" : "Import a world"}
            <input type="file" accept=".zip,application/zip" disabled={importing} onChange={(e) => importFile(e.target.files?.[0])} />
          </label>
        </div>
        )}
        {error && <div className="error">{error}</div>}
        {worlds && worlds.length === 0 && (
          <div className="empty muted">
            <p>
              {isHost
                ? "No worlds yet. Your first one takes a few minutes to generate on a mid-range GPU."
                : "No worlds yet. Ask the host for an invite code."}
            </p>
          </div>
        )}
        {worlds && worlds.length > 0 && (
          <ul className="atlas">
            {worlds.map((w) => (
              <li key={w.id}>
                <div>
                  <a className="world-name" href={`#/world/${w.id}/play`}>
                    {w.status === "ready" ? w.name : w.name || "Unnamed world"}
                  </a>
                  {w.tagline && <span className="tagline">{w.tagline}</span>}
                  {w.status === "generating" && <span className="status-note">Still being created</span>}
                  {w.status === "review" && <span className="status-note">Waiting for you to review a step. Open it to continue.</span>}
                  {w.status === "failed" && <span className="status-note failed">Creation stopped partway. Open it to resume.</span>}
                </div>
                {isHost && (
                  <span className="world-actions">
                    {(w.status === "ready" || w.status === "failed") && (
                      <a className="btn btn-quiet" href={`#/rebuild/${w.id}`} title="Keep the parts you choose and make the rest again">
                        Rebuild
                      </a>
                    )}
                    <button className="btn btn-quiet btn-danger" onClick={() => remove(w)}>
                      Delete
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
