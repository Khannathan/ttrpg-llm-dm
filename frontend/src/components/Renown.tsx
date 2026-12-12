// Renown and squires (see app/play/renown.py, app/play/squires.py): good deeds earn renown in
// the region where they happen, spent there on favours; a squire carries a second pack,
// runs errands in real time, and in time may ask to join as a companion.
import { useEffect, useState } from "react";
import { api, type PlayState, type RenownView } from "../api";

type Run = (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;

export function RenownPanel({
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
  const [view, setView] = useState<RenownView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [qty, setQty] = useState(10);
  const reload = () =>
    api
      .renown(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  useEffect(() => {
    reload();
    const away = view?.squire?.errand?.seconds_left;
    if (!away) return;
    const t = window.setTimeout(reload, (away + 1) * 1000);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, busy, view?.squire?.errand?.seconds_left]);
  const act = async (fn: () => Promise<RenownView>) => {
    setError(null);
    try {
      setView(await fn());
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const off = !!busy || inFight;
  const sq = view?.squire;
  const here = view?.regions.find((r) => r.here);
  return (
    <div className="gear-view renown-view">
      <header className="gear-head">
        <div>
          <h2>Renown</h2>
          <p className="muted">
            Good deeds earn renown in the region where you do them: quests, great foes felled, relics freed, people won
            over (at most {view?.daily_cap ?? 200} a day in each region). Spend it there on favours; your standing never
            drops when you do.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Asking around…</p>}
      {view && (
        <>
          <section>
            <h3>Regions</h3>
            {view.regions.length ? (
              <ul className="renown-list">
                {view.regions.map((r) => (
                  <li key={r.region_id} className="renown-region">
                    <strong>{r.name}</strong>{" "}
                    <span className="muted">
                      · {r.title} · {r.points} earned, {r.free} to spend{r.here ? " · you are here" : ""}
                    </span>
                    <ul className="renown-buffs">
                      {r.buffs.map((b) => (
                        <li key={b.id}>
                          <span>
                            {b.label} {b.rank}/{view.max_rank}
                            {b.text && <span className="muted"> ({b.text})</span>}
                          </span>
                          {r.here && b.cost !== null && (
                            <button
                              className="btn btn-small"
                              disabled={off || r.free < b.cost}
                              title={`Next: ${b.next}`}
                              onClick={() => act(() => api.renownBuy(worldId, b.id))}
                            >
                              Raise ({b.cost})
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No region knows your name yet.</p>
            )}
            {!here && <p className="muted small">Favours are bought in the region they apply to.</p>}
          </section>
          <section>
            <h3>Chronicle</h3>
            <p className="muted">
              Lore found (1), people met (2) and delves cleared (5) fill each region&apos;s chronicle. At 10, 25, 50
              and 100 points it pays gold and renown there, and a card offer at the last two. Story scenes in a row:{" "}
              {view.streak} (every 4th pays bonus XP; a grind fight starts the count again).
            </p>
            {view.chronicle.length ? (
              <ul className="renown-list">
                {view.chronicle.map((c) => (
                  <li key={c.region_id}>
                    <strong>{c.name}</strong>{" "}
                    <span className="muted">
                      · {c.points} points{c.next ? ` (next at ${c.next})` : " (complete)"} · {c.lore} lore, {c.people}{" "}
                      people, {c.delves} delves
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">Nothing written yet.</p>
            )}
          </section>
          <section>
            <h3>Squire</h3>
            {!sq ? (
              view.town ? (
                <button className="btn" disabled={off} onClick={() => act(() => api.squire(worldId, "hire"))}>
                  Hire a squire in {view.town} ({view.hire_cost} gold, then {view.wage} a day)
                </button>
              ) : (
                <p className="muted">Hire a squire in a town. They carry a second pack and run errands for you.</p>
              )
            ) : (
              <div className="squire">
                <p>
                  <strong>{sq.name}</strong>{" "}
                  <span className="muted">
                    · {sq.people} of {sq.from} · {sq.errands} errand{sq.errands === 1 ? "" : "s"} run · {sq.wage} gold a day
                  </span>
                </p>
                {sq.errand ? (
                  <p>
                    Away: {sq.errand.label.toLowerCase()}. Back in about {Math.max(1, Math.ceil(sq.errand.seconds_left / 60))}{" "}
                    min.
                  </p>
                ) : (
                  <>
                    <div className="squire-orders">
                      <button
                        className="btn"
                        disabled={off || !sq.pack.some((i) => !i.bound)}
                        onClick={() => act(() => api.squire(worldId, "sell"))}
                      >
                        Send to sell their pack
                      </button>
                      <label>
                        <input
                          type="number"
                          min={1}
                          max={30}
                          value={qty}
                          onChange={(e) => setQty(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
                        />{" "}
                        rations
                      </label>
                      <button className="btn" disabled={off} onClick={() => act(() => api.squire(worldId, "rations", "", qty))}>
                        Send for rations ({qty * view.ration_price} gold)
                      </button>
                      <button
                        className="btn"
                        disabled={off || sq.pack.length > 0}
                        title={sq.pack.length ? "Take your things back first" : undefined}
                        onClick={() => act(() => api.squire(worldId, "dismiss"))}
                      >
                        Let them go
                      </button>
                    </div>
                    {sq.can_promote && (
                      <p>
                        {sq.name} has seen enough of the road to fight beside you.{" "}
                        <button
                          className="btn"
                          disabled={off || !view.can_draft}
                          title={view.can_draft ? undefined : "In a town, with room in your party"}
                          onClick={async () => {
                            await onRun(`${sq.name} speaks up…`, () => api.squirePromote(worldId));
                            reload();
                          }}
                        >
                          Hear them out
                        </button>
                      </p>
                    )}
                    <div className="squire-packs">
                      <div>
                        <h4>
                          Their pack ({sq.pack.length}/{sq.slots})
                        </h4>
                        {sq.pack.length ? (
                          <ul>
                            {sq.pack.map((i) => (
                              <li key={i.id}>
                                {i.name}
                                {i.qty > 1 ? ` ×${i.qty}` : ""}{" "}
                                <button className="btn btn-small" disabled={off} onClick={() => act(() => api.squire(worldId, "take", i.id))}>
                                  Take
                                </button>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="muted small">Empty.</p>
                        )}
                      </div>
                      <div>
                        <h4>Yours</h4>
                        <ul>
                          {view.pack.map((i) => (
                            <li key={i.id}>
                              {i.name}
                              {i.qty > 1 ? ` ×${i.qty}` : ""}{" "}
                              <button
                                className="btn btn-small"
                                disabled={off || sq.pack.length >= sq.slots}
                                onClick={() => act(() => api.squire(worldId, "give", i.id))}
                              >
                                Hand over
                              </button>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  </>
                )}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
