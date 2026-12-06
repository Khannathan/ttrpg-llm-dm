// The quest log: offers waiting for an answer, quests under way, and the finished ones.
import { useState } from "react";
import type { Quest } from "../api";

type Act = (quest: Quest, action: "accept" | "decline" | "abandon") => void;

const SIZE: Record<Quest["size"], string> = {
  small: "An errand",
  medium: "A real undertaking",
  large: "A great task",
};

export function rewardText(q: Quest) {
  return `${q.reward.xp} XP and ${q.reward.gold} gold`;
}

export function QuestLog({ quests, busy, onAct, onClose }: { quests: Quest[]; busy: boolean; onAct: Act; onClose: () => void }) {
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
          {offered.map((q) => (
            <QuestCard key={q.id} q={q} busy={busy} onAct={onAct} />
          ))}
        </section>
      )}
      {active.length > 0 && (
        <section>
          <h3>Under way</h3>
          {active.map((q) => (
            <QuestCard key={q.id} q={q} busy={busy} onAct={onAct} />
          ))}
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

export function QuestCard({ q, busy, onAct, compact = false }: { q: Quest; busy: boolean; onAct: Act; compact?: boolean }) {
  const [sure, setSure] = useState(false);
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
