// The story log: what the DM, the dice and the fights said, newest at the bottom.
import { Component, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type Character, type PlayMessage, type PlayState, type Quest } from "../api";
import { Paragraphs } from "../md";
import { QuestCard } from "./Quests";

export function StoryOver({ name, onBegin }: { name: string; onBegin: () => void }) {
  return (
    <div className="story-over" role="status">
      <h2>{name}'s story is over</h2>
      <p>
        They died in battle. Begin again with another hero.
      </p>
      <p className="begin-row">
        <button className="btn btn-primary" onClick={onBegin}>
          Begin with another hero
        </button>
      </p>
    </div>
  );
}

export function StoryLog({
  messages,
  character,
  pendingText,
  busy,
  notice,
  live,
  freshAfter,
  recap,
  day,
  quests,
  onQuest,
}: {
  quests: Quest[];
  onQuest?: (q: Quest, action: "accept" | "decline" | "abandon") => void;
  messages: PlayMessage[];
  character: Character;
  pendingText: string | null;
  busy: string | null;
  notice: string | null;
  live: string;
  freshAfter: number;
  recap: string | null;
  day: number;
}) {
  const end = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages.length, pendingText, busy, live]);

  return (
    <div className="story-log" aria-live="polite">
      <div className="story-col">
        {messages.map((m, i) => (
          <Message
            key={m.id}
            m={m}
            name={character.name}
            first={i === 0}
            fresh={m.id > freshAfter}
            quests={quests}
            onQuest={onQuest}
          />
        ))}
        {recap && (
          <aside className="recap" aria-label="Previously">
            <h3>Previously, by day {day}</h3>
            <Paragraphs text={recap} />
          </aside>
        )}
        {notice && <p className="msg-mark msg-notice"><span>{notice}</span></p>}
        {pendingText && (
          <div className="msg msg-player">
            <span className="speaker">{character.name}</span>
            <p>{pendingText}</p>
          </div>
        )}
        {busy && live && (
          <div className="msg msg-dm msg-live">
            <Paragraphs text={live} />
          </div>
        )}
        {busy && <p className="msg-waiting">{live ? "Still writing…" : busy}</p>}
        <div ref={end} />
      </div>
    </div>
  );
}

// What happened before, for a player coming back: the rolling summary of older events.
// (Until there is one, the story log above already shows everything.)
export function recapText(s: PlayState): string | null {
  return s.recap?.trim() || null;
}

type MessageProps = {
  m: PlayMessage;
  name: string;
  first: boolean;
  fresh: boolean;
  quests: Quest[];
  onQuest?: (q: Quest, action: "accept" | "decline" | "abandon") => void;
};

// One story line. If its data isn't what the drawing code expects (an older or newer
// save, a new kind of roll), show its plain text instead of taking the whole page down.
export class Message extends Component<MessageProps, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidCatch(error: unknown) {
    console.error(`Story line ${this.props.m.id} (${this.props.m.kind}) couldn't be drawn:`, error);
  }
  render(): ReactNode {
    const { m } = this.props;
    if (this.state.broken)
      return (
        <p className={`msg-mark msg-${m.kind}`}>
          <span>{m.text}</span>
        </p>
      );
    return <MessageBody {...this.props} />;
  }
}

function MessageBody({ m, name, first, fresh, quests, onQuest }: MessageProps) {
  switch (m.kind) {
    case "quest": {
      // An offer still waiting for an answer gets its card right in the story.
      const q = m.data.event === "offered" ? quests.find((x) => x.id === m.data.quest?.id && x.status === "offered") : undefined;
      if (q && onQuest) return <QuestCard q={q} busy={false} onAct={onQuest} compact />;
      return (
        <p className={`msg-mark msg-quest ${m.data.event ?? ""}`}>
          <span>{m.text}</span>
        </p>
      );
    }
    case "dm":
      return (
        <div className={`msg msg-dm${first ? " narration" : ""}`}>
          {first && m.data.title && <h2>{m.data.title}</h2>}
          <Paragraphs text={m.text} />
        </div>
      );
    case "chat":
      return (
        <div className="msg msg-chat">
          <span className="speaker">{m.data.name}, to the party</span>
          <p>{m.text}</p>
        </div>
      );
    case "skill":
      return (
        <p className={`msg-mark msg-skill${m.data.type === "level" ? " level" : ""}`}>
          <span>{m.text}</span>
        </p>
      );
    case "party":
      return (
        <p className="msg-mark msg-party">
          <span>{m.text}</span>
        </p>
      );
    case "player":
      return (
        <div className="msg msg-player">
          <span className="speaker">{m.data.name ?? name}</span>
          <p>{m.text}</p>
        </div>
      );
    case "roll":
      // Deck skill checks (challenges) are played with cards, not a d20.
      return m.data?.challenge && !m.data?.roll ? <ChallengeCard m={m} /> : <RollCard m={m} fresh={fresh} />;
    case "camp":
      return (
        <div className="msg msg-dm msg-camp">
          <h3 className="camp-head">At camp</h3>
          <Paragraphs text={m.text} />
        </div>
      );
    case "companion":
      return (
        <div className="msg msg-player msg-companion">
          <span className="speaker">{m.data.name}</span>
          <p>{m.text}</p>
        </div>
      );
    case "combat":
      if (m.data.event === "start" || m.data.event === "end")
        return <p className={`msg-combat-mark ${m.data.status ?? "start"}`}>{m.text}</p>;
      return <CombatLine m={m} fresh={fresh} />;
    case "news":
      return (
        <div className="msg msg-news">
          <h3 className="camp-head">While you rested</h3>
          <ul>
            {(m.data.items ?? []).map((n: { text: string; day: number }, i: number) => (
              <li key={i}>{n.text}</li>
            ))}
          </ul>
        </div>
      );
    case "reputation":
      return (
        <p className={`msg-mark msg-reputation ${m.data.change > 0 ? "up" : "down"}`}>
          <span>{m.text}</span>
        </p>
      );
    default:
      return (
        <p className={`msg-mark msg-${m.kind}`}>
          <span>{m.text}</span>
        </p>
      );
  }
}

export function RollCard({ m, fresh }: { m: PlayMessage; fresh: boolean }) {
  const { roll, check, success, natural } = m.data;
  const kept: number = roll.kept[0];
  const rolling = useTumble(fresh, 20, kept);
  return (
    <div className={`roll-card ${success ? "ok" : "fail"}${rolling.done ? "" : " rolling"}`}>
      <span className={`d20${rolling.done ? "" : " tumbling"}`} aria-hidden="true">
        <span>{rolling.face}</span>
      </span>
      <div>
        <div className="roll-what">
          {check.label} check{check.mode !== "normal" ? ` with ${check.mode}` : ""} to {check.reason}
        </div>
        <div className="roll-math num">
          {roll.rolls.length > 1 && <span className="muted">rolled {roll.rolls.join(" and ")}, kept {kept} · </span>}
          {kept}
          {roll.modifier !== 0 && ` ${roll.modifier > 0 ? "+" : "−"} ${Math.abs(roll.modifier)}`} = <strong>{roll.total}</strong> against DC{" "}
          {check.dc}
          {natural === 20 && " · natural 20"}
          {natural === 1 && " · natural 1"}
        </div>
      </div>
      <span className="verdict">{rolling.done ? (success ? "Success" : "Failure") : ""}</span>
    </div>
  );
}

// How a deck skill check ended: points scored against the target, round by round.
export function ChallengeCard({ m }: { m: PlayMessage }) {
  const { challenge: ch, success } = m.data;
  const rounds: number = ch.round ?? ch.log?.length ?? 0;
  return (
    <div className={`roll-card ${success ? "ok" : "fail"}`}>
      <span className="d20" aria-hidden="true">
        <span>{ch.score}</span>
      </span>
      <div>
        <div className="roll-what">
          {ch.label} challenge{ch.mode && ch.mode !== "normal" ? ` with ${ch.mode}` : ""} to {String(ch.reason ?? "").replace(/^to\s+/i, "")}
        </div>
        <div className="roll-math num">
          <strong>{ch.score}</strong> of {ch.target} points in {rounds} round{rounds === 1 ? "" : "s"} · DC {ch.dc}
          {!success && ch.stake?.text ? ` · cost ${ch.stake.text}` : ""}
        </div>
      </div>
      <span className="verdict">{success ? "Success" : "Failure"}</span>
    </div>
  );
}

// A short tumble of random faces before a fresh roll settles (skipped for reduced motion).
export function useTumble(fresh: boolean, sides: number, final: number) {
  const still = !fresh || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const [face, setFace] = useState(still ? final : 1 + Math.floor(Math.random() * sides));
  const [done, setDone] = useState(still);
  useEffect(() => {
    if (still) return;
    const spin = window.setInterval(() => setFace(1 + Math.floor(Math.random() * sides)), 70);
    const stop = window.setTimeout(() => {
      window.clearInterval(spin);
      setFace(final);
      setDone(true);
    }, 650);
    return () => {
      window.clearInterval(spin);
      window.clearTimeout(stop);
    };
  }, [still, sides, final]);
  return { face, done };
}

// Dice faces with the modifier laid out: [14] + 5 = 19.
export function DiceMath({ roll, extra }: { roll: { rolls: number[]; kept: number[]; modifier: number; total: number }; extra?: { kept: number[] } }) {
  const faces = [...roll.kept, ...(extra?.kept ?? [])];
  const total = roll.total + (extra ? faces.slice(roll.kept.length).reduce((a, b) => a + b, 0) : 0);
  return (
    <span className="dice-math num">
      {faces.map((f, i) => (
        <span key={i} className="die">
          {f}
        </span>
      ))}
      {roll.modifier !== 0 && <span className="mod">{roll.modifier > 0 ? `+ ${roll.modifier}` : `− ${Math.abs(roll.modifier)}`}</span>}
      {(faces.length > 1 || roll.modifier !== 0) && <span className="eq">= {total}</span>}
    </span>
  );
}

export function CombatLine({ m, fresh }: { m: PlayMessage; fresh: boolean }) {
  const d = m.data;
  if (d.type === "attack") {
    const mine = d.attacker_side === "party";
    return (
      <p className={`msg-combat ${mine ? "mine" : "theirs"}${fresh ? " fresh" : ""}`}>
        <span className="who">{d.attacker}</span> → {d.target} with {d.attack_name}: <DiceMath roll={d.roll} />{" "}
        <span className="muted">vs AC {d.target_ac}</span>{" "}
        {d.hit ? (
          <>
            <strong>{d.crit ? "critical hit" : "hit"}</strong> for{" "}
            {d.damage ? <DiceMath roll={d.damage} extra={d.crit_extra} /> : null}{" "}
            <strong className="num">{d.damage_total}</strong> damage
            {d.target_down && <span className="down"> · {d.target} falls</span>}
            {d.rider && <Rider name={d.target} r={d.rider} />}
          </>
        ) : (
          <span className="muted">miss</span>
        )}
      </p>
    );
  }
  if (d.type === "power") {
    const mine = d.actor_side === "party";
    return (
      <div className={`msg-combat msg-power ${mine ? "mine" : "theirs"}${fresh ? " fresh" : ""}`}>
        <span className="who">{d.actor}</span> uses <strong>{d.power}</strong>
        {d.spent ? <span className="muted"> ({d.spent})</span> : null}
        <ul>
          {d.targets.map((t: any, i: number) => (
            <li key={i}>
              {t.name}:{" "}
              {d.effect === "attack" && (
                <>
                  <DiceMath roll={t.roll} /> <span className="muted">vs AC {t.ac}</span>{" "}
                  {t.hit ? (
                    <>
                      hit for <DiceMath roll={t.damage} /> <strong className="num">{t.damage_total}</strong>
                    </>
                  ) : (
                    <span className="muted">miss</span>
                  )}
                </>
              )}
              {d.effect === "blast" && (
                <>
                  save <DiceMath roll={t.save} /> <span className="muted">vs DC {t.dc}</span> {t.saved ? "saved, half" : "failed"}:{" "}
                  <strong className="num">{t.damage_total}</strong> damage
                </>
              )}
              {d.effect === "heal" && (
                <>
                  <DiceMath roll={t.roll} /> heals <strong className="num">{t.healed}</strong>
                </>
              )}
              {d.effect === "shield" && (
                <>
                  <DiceMath roll={t.roll} /> ward of <strong className="num">{t.ward}</strong>
                </>
              )}
              {d.effect === "strike" && (
                <>
                  <DiceMath roll={t.blow.roll} /> <span className="muted">vs AC {t.blow.target_ac}</span>{" "}
                  {t.blow.hit ? (
                    <>
                      hit for <strong className="num">{t.blow.damage_total}</strong>
                    </>
                  ) : (
                    <span className="muted">miss</span>
                  )}
                </>
              )}
              {t.down && <span className="down"> · falls</span>}
              {t.condition && <span className="cond"> · now {t.condition}</span>}
              {t.rider && <Rider name="" r={t.rider} />}
            </li>
          ))}
        </ul>
      </div>
    );
  }
  if (d.cards) {
    const theirs = d.side === "foe" || ["charge", "foe_guard", "buff", "phase", "stunned", "shaken", "flee", "yield", "afflict", "junk"].includes(d.type);
    const loud = ["phase", "charge", "down", "end"].includes(d.type);
    return (
      <p className={`msg-combat ${theirs ? "theirs" : "mine"}${loud ? ` event ev-${d.type}` : ""}${fresh ? " fresh" : ""}`}>{m.text}</p>
    );
  }
  const loud = ["special", "phase", "morale", "charge"].includes(d.type);
  return <p className={`msg-combat${loud ? ` event ev-${d.type}` : ""}${fresh ? " fresh" : ""}`}>{m.text}</p>;
}

export function Rider({ name, r }: { name: string; r: { label: string; condition: string; save: any; dc: number; saved: boolean } }) {
  return (
    <span className="cond">
      {" "}
      · {r.label}: {name ? `${name} ` : ""}saves <DiceMath roll={r.save} /> <span className="muted">vs DC {r.dc}</span>{" "}
      {r.saved ? "and shrugs it off" : <strong>{`and is ${r.condition}`}</strong>}
    </span>
  );
}
