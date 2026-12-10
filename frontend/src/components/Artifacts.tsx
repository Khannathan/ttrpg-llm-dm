// Artifacts of Power (see app/play/artifacts.py): artifacts grow with you, tier up with boss
// essence into an evolution you choose; one is worn (two with a rare cape). A level-1 hero can
// design their own.
import { useEffect, useState } from "react";
import { api, type ArtifactsView } from "../api";

export function ArtifactsPanel({ worldId, busy, inFight, onClose }: { worldId: string; busy: string | null; inFight: boolean; onClose: () => void }) {
  const [view, setView] = useState<ArtifactsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [name, setName] = useState("");
  const [slot, setSlot] = useState("weapon");
  const [about, setAbout] = useState("");
  useEffect(() => {
    api
      .artifacts(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);
  const act = async (body: Parameters<typeof api.artifactAct>[1]) => {
    setError(null);
    setWorking(true);
    try {
      setView(await api.artifactAct(worldId, body));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWorking(false);
    }
  };
  const off = !!busy || inFight || working;
  return (
    <div className="gear-view artifacts-view">
      <header className="gear-head">
        <div>
          <h2>Artifacts of Power</h2>
          <p className="muted">
            Each world boss guards one artifact, and only one of each exists. Artifacts grow as you fight, and at levels{" "}
            {view?.tiers.join(", ") ?? "20, 40, 60, 80"} tier up with boss essence into an evolution you choose. Wear one (
            {view?.slots === 2 ? "two, thanks to your cape" : "two with a rare cape"}); equip them from your pack.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">…</p>}
      {view && (
        <>
          <section>
            <h3>Yours</h3>
            <p className="small muted">Boss essence in your pack: {view.essence}</p>
            {view.artifacts.length ? (
              <ul className="renown-list">
                {view.artifacts.map((a) => (
                  <li key={a.id} className="renown-region">
                    <strong>{a.name}</strong>{" "}
                    <span className="muted">
                      · {a.kind} · level {a.level}/{view.max_level} ({a.xp}/{a.xp_next} XP) · tier {a.tier}
                      {a.equipped ? " · worn" : ""}
                    </span>
                    {a.description && <p className="small">{a.description}</p>}
                    {a.evolutions.length > 0 && (
                      <ul className="small">
                        {a.evolutions.map((e, i) => (
                          <li key={i}>
                            <strong>{e.name}</strong>: {e.text}
                          </li>
                        ))}
                      </ul>
                    )}
                    {a.offer ? (
                      <div className="build-new">
                        <h4>Choose its evolution</h4>
                        <ul>
                          {a.offer.map((o, i) => (
                            <li key={i}>
                              <button className="btn btn-small" disabled={off} onClick={() => act({ action: "evolve", item_id: a.id, index: i })}>
                                {o.name}
                              </button>{" "}
                              <span className="small">{o.text}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : a.can_tier ? (
                      <button
                        className="btn btn-small"
                        disabled={off || view.essence < a.essence_needed}
                        onClick={() => act({ action: "tier", item_id: a.id })}
                      >
                        {working ? "The essence stirs…" : `Tier up (${a.essence_needed} essence)`}
                      </button>
                    ) : (
                      a.next_tier && <p className="muted small">Next tier at level {a.next_tier}.</p>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">You hold no artifact yet.</p>
            )}
          </section>
          {view.can_design && (
            <section>
              <h3>Design your own</h3>
              <p className="muted small">Once, while your hero is level 1: an artifact of your own that grows with you.</p>
              <div className="squire-orders">
                <input value={name} maxLength={40} placeholder="Its name" onChange={(e) => setName(e.target.value)} />
                <select value={slot} onChange={(e) => setSlot(e.target.value)} aria-label="Kind">
                  <option value="weapon">Weapon</option>
                  <option value="armor">Armor</option>
                  <option value="cape">Cape</option>
                </select>
              </div>
              <textarea value={about} maxLength={300} rows={2} placeholder="What is it? Where did it come from?" onChange={(e) => setAbout(e.target.value)} />
              <button className="btn" disabled={off || name.trim().length < 3} onClick={() => act({ action: "design", name, slot, description: about })}>
                Make it
              </button>
            </section>
          )}
          {view.world.length > 0 && (
            <section>
              <h3>Known artifacts</h3>
              <ul className="small">
                {view.world.map((w) => (
                  <li key={w.name}>
                    {w.name} ({w.slot}), guarded by {w.boss}: {w.held ? "someone holds it" : `${w.chance}% chance per kill (${w.kills} kills so far)`}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
