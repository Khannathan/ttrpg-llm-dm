// Ships (see app/play/ships.py): buy at ports or build at your own shipyard, choose the ship
// you sail, set sail as a fleet, go ashore, repair.
import { useEffect, useState } from "react";
import { api, type ShipsView } from "../api";

export function ShipsPanel({ worldId, busy, inFight, onClose }: { worldId: string; busy: string | null; inFight: boolean; onClose: () => void }) {
  const [view, setView] = useState<ShipsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  useEffect(() => {
    api
      .ships(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);
  const act = async (body: Parameters<typeof api.shipAct>[1]) => {
    setError(null);
    try {
      setView(await api.shipAct(worldId, body));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const off = !!busy || inFight;
  return (
    <div className="gear-view ships-view">
      <header className="gear-head">
        <div>
          <h2>Ships</h2>
          <p className="muted">
            Every hero sails their own ship; the party sails as a fleet at the slowest ship's pace. Only sea-going ships
            cross open ocean. At sea you eat rations as on the road, and the sea has trouble of its own.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Down to the docks…</p>}
      {view && (
        <>
          <section>
            {view.sailing ? (
              <p>
                <strong>Under sail.</strong> Pick a destination on the map, over the water.{" "}
                {!view.at_sea && (
                  <button className="btn btn-small" disabled={off} onClick={() => act({ action: "ashore" })}>
                    Go ashore
                  </button>
                )}
              </p>
            ) : (
              <p>
                <button className="btn" disabled={off || !!view.can_sail} title={view.can_sail || undefined} onClick={() => act({ action: "sail" })}>
                  Set sail
                </button>{" "}
                {view.can_sail && <span className="muted small">{view.can_sail}.</span>}
              </p>
            )}
          </section>
          <section>
            <h3>Your ships</h3>
            {view.ships.length ? (
              <ul className="renown-buffs">
                {view.ships.map((s) => (
                  <li key={s.id}>
                    <span>
                      <strong>{s.name}</strong>{" "}
                      <span className="muted">
                        {s.label} · hull {s.hull}/{s.max_hull} · speed {s.speed} · {s.ocean ? "sea-going" : "coast and lakes"}
                        {s.crew ? ` · crew ${s.crew}` : ""}
                        {s.guns ? ` · ${s.guns} guns` : ""}
                        {s.active ? " · the ship you sail" : ""}
                        {!s.ready ? ` · ready on day ${s.ready_day}` : ""}
                      </span>
                    </span>
                    <span>
                      {!s.active && (
                        <button className="btn btn-small" disabled={off} onClick={() => act({ action: "choose", ship_id: s.id })}>
                          Sail this one
                        </button>
                      )}
                      {view.port && s.repair > 0 && (
                        <button className="btn btn-small" disabled={off} onClick={() => act({ action: "repair", ship_id: s.id })}>
                          Repair ({s.repair} gold)
                        </button>
                      )}
                      {view.port && !view.sailing && (
                        <button className="btn btn-small" disabled={off} onClick={() => act({ action: "sell", ship_id: s.id })}>
                          Sell
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">You have no ship. Buy one at a port.</p>
            )}
            {view.crew_needed > 0 && <p className="muted small">Your ship needs {view.crew_needed} crew.</p>}
          </section>
          {(view.for_sale.length > 0 || view.build.length > 0) && (
            <section>
              <h3>{view.port ? `The docks of ${view.port}` : "Your shipyard"}</h3>
              <input value={name} maxLength={40} placeholder="Name the ship (optional)" onChange={(e) => setName(e.target.value)} />
              <ul className="renown-buffs">
                {view.for_sale.map((t) => (
                  <li key={t.type}>
                    <span>
                      {t.label}{" "}
                      <span className="muted small">
                        speed {t.speed} · hull {t.hull} · {t.ocean ? "sea-going" : "coast and lakes"}
                        {t.crew ? ` · crew ${t.crew}` : ""}
                        {t.guns ? ` · ${t.guns} guns` : ""}
                      </span>
                    </span>
                    <button className="btn btn-small" disabled={off} onClick={() => act({ action: "buy", kind: t.type, name })}>
                      Buy ({t.price} gold)
                    </button>
                  </li>
                ))}
                {view.build.map((t) => (
                  <li key={`b-${t.type}`}>
                    <span>
                      Build a {t.label.toLowerCase()}{" "}
                      <span className="muted small">
                        {t.gold} gold, {t.wood} wood, {t.metal} metal, {t.days} day(s)
                      </span>
                    </span>
                    <button className="btn btn-small" disabled={off} onClick={() => act({ action: "order", kind: t.type, name })}>
                      Lay the keel
                    </button>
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
