// Mounts (see app/play/mounts.py): rarity sets speed, the party rides at its slowest
// rider's pace, one mount stays with you and the rest live in rented stables.
import { useEffect, useState } from "react";
import { api, type MountsView, type PlayState } from "../api";

type Run = (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;
type Action = "ride" | "dismount" | "stable" | "buy" | "sell" | "horn";

const pace = (n: number) => `${n.toFixed(2).replace(/0$/, "")}x`;

export function MountsPanel({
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
  const [view, setView] = useState<MountsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = () =>
    api
      .mounts(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, busy]);
  const act = async (action: Action, id = "") => {
    await onRun("At the stable…", () => api.mountAction(worldId, action, id));
    reload();
  };
  const mythic = async () => {
    if (await onRun("The beast rears…", () => api.mythicFight(worldId))) onClose();
  };
  const off = !!busy || inFight;
  return (
    <div className="gear-view mounts-view">
      <header className="gear-head">
        <div>
          <h2>Mounts</h2>
          <p className="muted">
            A mount makes journeys shorter: from 1.25 times as fast (common) to 2.5 times (mythic). The party rides at its
            slowest rider's pace. One mount stays with you; the others live in town stables, rented by the day.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Checking the stables…</p>}
      {view && (
        <>
          <p>
            Your party travels at <strong>{pace(view.pace)}</strong> walking pace.
            {view.owed > 0 && <span className="upkeep loss"> You owe {view.owed} gold in upkeep: stabled mounts stay put until you pay.</span>}
          </p>
          <section>
            <h3>Your mounts</h3>
            {view.mounts.length ? (
              <ul className="pet-list">
                {view.mounts.map((m) => (
                  <li key={m.id} className={`pet ${m.rarity}${m.equipped ? " active" : ""}`}>
                    <strong>{m.name}</strong> <span className="rarity">{m.mythic ? "mythic" : m.rarity}</span>{" "}
                    <span className="muted">
                      · {pace(m.speed)} · {m.equipped ? "you ride it" : m.stable ? `in the stable in ${m.stable} (${m.rent} gold a day)` : "with you"}
                    </span>
                    {m.description && <p className="small">{m.description}</p>}
                    <div className="begin-row">
                      {m.equipped ? (
                        <button className="btn" disabled={off} onClick={() => act("dismount")}>
                          Go on foot
                        </button>
                      ) : (
                        <button className="btn btn-primary" disabled={off} onClick={() => act("ride", m.id)}>
                          Ride
                        </button>
                      )}
                      {view.stable_here && !m.stable && (
                        <button className="btn" disabled={off} onClick={() => act("stable", m.id)}>
                          Leave in the stable here
                        </button>
                      )}
                      {view.stable_here && !m.mythic && (
                        <button className="btn btn-quiet" disabled={off} onClick={() => act("sell", m.id)}>
                          Sell for {m.sell} gold
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">You go on foot. Buy a mount at a town's stable, blow a Mount Horn, or win a mythic beast.</p>
            )}
          </section>
          {view.horns.length > 0 && (
            <section>
              <h3>Mount Horns</h3>
              <ul className="pet-list">
                {view.horns.map((h) => (
                  <li key={h.id} className={`pet ${h.rarity}`}>
                    <strong>{h.name}</strong>
                    {h.qty > 1 && <span className="muted"> × {h.qty}</span>}
                    <button className="btn" disabled={off} onClick={() => act("horn", h.id)}>
                      Blow it
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {view.stable_here && (
            <section>
              <h3>The stablemaster in {view.town}</h3>
              <ul className="pet-list">
                {view.for_sale.map((m) => (
                  <li key={m.id} className={`pet ${m.rarity}`}>
                    <strong>{m.name}</strong> <span className="rarity">{m.rarity}</span> <span className="muted">· {pace(m.speed)}</span>
                    <button className="btn" disabled={off} onClick={() => act("buy", m.id)}>
                      Buy for {m.price} gold
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {view.mythic && (
            <section className="grind-here lair lair-world">
              <h3>{view.mythic.name}</h3>
              <p>{view.mythic.description}</p>
              <p className="grind-meta">Level {view.mythic.level} · master it in a fight and it's yours (bound to you)</p>
              {view.mythic.won ? (
                <p className="muted">It already bowed to you.</p>
              ) : (
                <button className="btn btn-primary" disabled={off} onClick={mythic}>
                  Challenge {view.mythic.name}
                </button>
              )}
            </section>
          )}
          {view.mythic_known.length > 0 && !view.mythic && (
            <section>
              <h3>Mythic beasts</h3>
              <ul>
                {view.mythic_known.map((m) => (
                  <li key={m.name}>
                    {m.name}, somewhere in {m.region} (level {m.level}){" "}
                    <a href={`#/world/${worldId}/map/${m.hex[0]},${m.hex[1]}`}>Show on map</a>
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
