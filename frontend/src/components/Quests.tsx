// The quest log: offers waiting for an answer, quests under way, and the finished ones.
import { useState } from "react";
import { api, type Quest } from "../api";
import { key } from "../hex";

type Act = (quest: Quest, action: "accept" | "decline" | "abandon") => void;
type Pin = (quest: Quest, placeId: string | null) => void;
type Place = { id: string; name: string; kind: string };

const SOURCE: Record<string, string> = { dm: "", giver: " (where the giver lives)", player: " (your pin)" };

const SIZE: Record<Quest["size"], string> = {
  small: "An errand",
  medium: "A real undertaking",
  large: "A great task",
};

export function rewardText(q: Quest) {
  return `${q.reward.xp} XP and ${q.reward.gold} gold`;
}

export function QuestLog({
  worldId,
  quests,
  busy,
  onAct,
  onPin,
  onClose,
}: {
  worldId: string;
  quests: Quest[];
  busy: boolean;
  onAct: Act;
  onPin: Pin;
  onClose: () => void;
}) {
  const [places, setPlaces] = useState<Place[] | null>(null);
  // The places a quest can be pinned to: towns and sites you've seen, and every region.
  const loadPlaces = () => {
    if (places) return;
    api.map(worldId).then((m) => {
      const seen = new Set(m.revealed.map(([c, r]) => key(c, r)));
      const features = Object.values(m.features)
        .filter((f) => f.hex && seen.has(key(f.hex[0], f.hex[1])))
        .map((f) => ({ id: f.id, name: f.name, kind: f.kind === "settlement" ? "Towns" : "Places" }));
      const regions = Object.values(m.regions).map((r) => ({ id: r.id, name: r.name, kind: "Regions" }));
      setPlaces([...features, ...regions].sort((a, b) => a.name.localeCompare(b.name)));
    });
  };
  const card = (q: Quest) => (
    <QuestCard key={q.id} q={q} busy={busy} onAct={onAct} worldId={worldId} onPin={onPin} places={places} onWantPlaces={loadPlaces} />
  );
  const offered = quests.filter((q) => q.status === "offered");
  const active = quests.filter((q) => q.status === "active");
  const closed = quests.filter((q) => !["offered", "active"].includes(q.status)).reverse();
  return (
    <div className="gear-view quest-log">
      <header className="gear-head">
        <div>
          <h2>Quests</h2>
          <p className="muted">
            People ask for help as you travel. Take on what you like; the DM tracks each step and the game pays the reward when
            it's done.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {quests.length === 0 && <p className="muted">No one has asked anything of you yet. Talk to people.</p>}
      {offered.length > 0 && (
        <section>
          <h3>Waiting for your answer</h3>
          {offered.map(card)}
        </section>
      )}
      {active.length > 0 && (
        <section>
          <h3>Under way</h3>
          {active.map(card)}
        </section>
      )}
      {closed.length > 0 && (
        <section>
          <h3>Finished</h3>
          {closed.map((q) => (
            <QuestCard key={q.id} q={q} busy={busy} onAct={onAct} />
          ))}
        </section>
      )}
    </div>
  );
}

export function QuestCard({
  q,
  busy,
  onAct,
  compact = false,
  worldId,
  onPin,
  places,
  onWantPlaces,
}: {
  q: Quest;
  busy: boolean;
  onAct: Act;
  compact?: boolean;
  worldId?: string;
  onPin?: Pin;
  places?: Place[] | null;
  onWantPlaces?: () => void;
}) {
  const [sure, setSure] = useState(false);
  const [pinning, setPinning] = useState(false);
  const pin = (placeId: string | null) => {
    onPin?.(q, placeId);
    setPinning(false);
  };
  const closed = !["offered", "active"].includes(q.status);
  const ending = { completed: `Completed on day ${q.day_closed}`, failed: `Failed on day ${q.day_closed}`, abandoned: `Abandoned on day ${q.day_closed}` } as Record<
    string,
    string
  >;
  return (
    <article className={`quest-card ${q.status}`}>
      <h4>{q.title}</h4>
      <p className="quest-giver">
        For {q.giver}. {SIZE[q.size]}, worth {rewardText(q)}.
      </p>
      {q.summary && <p className="quest-summary">{q.summary}</p>}
      <ol className="quest-steps">
        {q.objectives.map((s, i) => (
          <li key={i} className={s.done ? "done" : undefined}>
            <span className="tick" aria-hidden="true">
              {s.done ? "✓" : ""}
            </span>
            <span>{s.text}</span>
            {s.done && <span className="sr-only"> (done)</span>}
          </li>
        ))}
      </ol>
      {!closed && worldId && !compact && (
        <div className="quest-where">
          {q.marker ? (
            <p>
              Marked at <strong>{q.marker.place}</strong>
              {SOURCE[q.marker.source] ?? ""}. <a href={`#/world/${worldId}/map/${q.marker.hex[0]},${q.marker.hex[1]}`}>Show on map</a>
            </p>
          ) : (
            <p className="muted">No marker on the map.</p>
          )}
          {onPin && pinning && (
            <p className="begin-row">
              <label className="sr-only" htmlFor={`pin-${q.id}`}>
                Mark this quest at
              </label>
              <select id={`pin-${q.id}`} defaultValue="" disabled={busy || !places} onChange={(e) => pin(e.target.value || null)}>
                <option value="" disabled>
                  {places ? "Mark it at…" : "Loading places…"}
                </option>
                {["Towns", "Places", "Regions"].map((group) => (
                  <optgroup key={group} label={group}>
                    {(places ?? [])
                      .filter((p) => p.kind === group)
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
              {q.marker && (
                <button className="btn btn-quiet" disabled={busy} onClick={() => pin(null)}>
                  Remove marker
                </button>
              )}
              <button className="btn btn-quiet" onClick={() => setPinning(false)}>
                Cancel
              </button>
            </p>
          )}
          {onPin && !pinning && (
            <button
              className="link-btn"
              onClick={() => {
                onWantPlaces?.();
                setPinning(true);
              }}
            >
              {q.marker ? "Move marker" : "Mark it on the map"}
            </button>
          )}
        </div>
      )}
      {closed && <p className={`quest-end ${q.status}`}>{ending[q.status]}</p>}
      {q.status === "offered" && (
        <p className="begin-row">
          <button className="btn btn-primary" disabled={busy} onClick={() => onAct(q, "accept")}>
            Accept
          </button>
          <button className="btn" disabled={busy} onClick={() => onAct(q, "decline")}>
            Decline
          </button>
        </p>
      )}
      {q.status === "active" && !compact && (
        <p className="begin-row">
          {sure ? (
            <>
              <button className="btn btn-danger" disabled={busy} onClick={() => onAct(q, "abandon")}>
                Abandon this quest
              </button>
              <button className="btn" onClick={() => setSure(false)}>
                Keep it
              </button>
            </>
          ) : (
            <button className="btn btn-quiet" onClick={() => setSure(true)}>
              Abandon…
            </button>
          )}
        </p>
      )}
    </article>
  );
}
