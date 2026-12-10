// Relics (see app/play/relics.py): quest relics worn in slots, curios that add small
// bonuses, and great relics made whole from shards found in the endgame grind spots.
import { useEffect, useState } from "react";
import { api, type GreatRelic, type PlayState, type RelicsView } from "../api";

type Run = (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;

function Power({
  relic,
  view,
  busy,
  inFight,
  onUse,
}: {
  relic: GreatRelic;
  view: RelicsView;
  busy: string | null;
  inFight: boolean;
  onUse: (power: string, target?: string) => void;
}) {
  const [target, setTarget] = useState("");
  const choices =
    relic.id === "town_teleport" ? view.towns : relic.id === "party_summon" ? view.heroes : relic.id === "mount_swap" ? (view.mounts ?? []) : null;
  const blocked = !!busy || inFight || relic.wait > 0 || (choices !== null && !target);
  return (
    <div className="begin-row">
      {choices && (
        <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label={relic.id === "town_teleport" ? "Where to" : "Who to call"}>
          <option value="">{relic.id === "town_teleport" ? "Pick a settlement you've visited…" : relic.id === "mount_swap" ? "Pick a mount…" : "Pick a hero…"}</option>
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      )}
      <button className="btn" disabled={blocked} onClick={() => onUse(relic.id, target)}>
        {relic.wait > 0 ? `Ready in ${Math.ceil(relic.wait / 60)} min` : "Use"}
      </button>
    </div>
  );
}

export function RelicsPanel({
  worldId,
  busy,
  inFight,
  onRun,
  onClose,
}: {
  worldId: string;
  busy: string | null;
  inFight: boolean;
  onRun: Run;
  onClose: () => void;
}) {
  const [view, setView] = useState<RelicsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = () =>
    api
      .relics(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, busy]);

  const seek = async (id: string) => {
    await onRun("Following the legend…", () => api.relicSeek(worldId, id));
    reload();
  };
  const guardian = async (id: string) => {
    if (await onRun("The guardian stirs…", () => api.relicGuardian(worldId, id))) onClose();
  };
  const wear = async (id: string, on: boolean) => {
    try {
      setView(await api.relicWear(worldId, id, on));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const use = async (power: string, target = "") => {
    await onRun("The relic wakes…", () => api.relicUse(worldId, power, target));
    reload();
  };

  const worn = view?.quest.filter((q) => q.worn).length ?? 0;
  const curios = view?.collection.filter((c) => c.owned).length ?? 0;
  return (
    <div className="gear-view relics-view">
      <header className="gear-head">
        <div>
          <h2>Relics</h2>
          <p className="muted">
            Quest relics lie guarded where their legends say: wear up to {view?.slots ?? 3}. Curios turn up now and then on
            the fallen and add a little each. The great relics are made whole from {view?.shards_needed ?? 100} shards found
            only in the deadliest grind spots.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Looking through your treasures…</p>}
      {view && (
        <>
          <section>
            <h3>
              Quest relics <span className="muted">({worn}/{view.slots} worn)</span>
            </h3>
            <ul className="relic-list">
              {view.quest.map((r) => (
                <li key={r.id} className={r.owned ? "relic owned" : "relic"}>
                  <strong>{r.name}</strong> <span className="muted">· {r.place}, {r.region} · level {r.level}</span>
                  <p>{r.owned ? r.description : r.legend}</p>
                  <p className="relic-power">
                    {r.passive} +1 to every check.
                  </p>
                  <div className="begin-row">
                    {r.owned && (
                      <button className="btn" disabled={!!busy || inFight} onClick={() => wear(r.id, !r.worn)}>
                        {r.worn ? "Take off" : "Wear"}
                      </button>
                    )}
                    {!r.owned && r.claimed && <span className="muted">Another hero has claimed it.</span>}
                    {!r.owned && !r.claimed && !r.quest && (
                      <button className="btn" disabled={!!busy || inFight} onClick={() => seek(r.id)}>
                        Follow the legend
                      </button>
                    )}
                    {r.quest === "active" && !r.guardian_here && <span className="muted">In your quest log.</span>}
                    {r.guardian_here && (
                      <button className="btn btn-primary" disabled={!!busy || inFight} onClick={() => guardian(r.id)}>
                        Face {r.guardian}
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3>
              Curios <span className="muted">({curios}/{view.collection.length})</span>
            </h3>
            <p className="muted">
              Yours add +{view.bonus.gold}% gold and +{view.bonus.xp}% XP from fights, and +{view.bonus.check} to checks
              (worn quest relics included).
            </p>
            <ul className="curio-grid">
              {view.collection.map((c) => (
                <li key={c.id} className={c.owned ? "curio owned" : "curio"} title={c.owned ? c.description : "Not found yet"}>
                  <strong>{c.owned ? c.name : "???"}</strong>
                  <span className="muted">{c.text}</span>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3>Great relics</h3>
            <ul className="relic-list">
              {view.uber.map((u) => (
                <li key={u.id} className={u.owned ? "relic owned" : "relic"}>
                  <strong>{u.name}</strong>
                  {u.description && <p>{u.description}</p>}
                  <p className="relic-power">{u.text}</p>
                  {u.owned ? (
                    <Power relic={u} view={view} busy={busy} inFight={inFight} onUse={use} />
                  ) : (
                    <div className="shard-bar" aria-label={`${u.shards} of ${view.shards_needed} shards`}>
                      <span style={{ width: `${(100 * u.shards) / view.shards_needed}%` }} />
                      <em>
                        {u.shards}/{view.shards_needed} shards
                      </em>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
