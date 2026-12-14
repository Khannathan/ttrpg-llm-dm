// Beside the story: what you say to the DM, your hero at a glance, spoils to share.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { api, type WorldClock, type Character, type Journey, type Leveling, type PlayState, type Title, type Wanted } from "../api";
import { ResourceLine } from "./Powers";
import { signed } from "./playUtil";

export function Composer({
  state,
  busy,
  error,
  onSay,
  onChat,
  onRoll,
  onChallenge,
}: {
  state: PlayState;
  busy: string | null;
  error: string | null;
  onSay: (text: string) => Promise<boolean>;
  onChat?: (text: string) => Promise<boolean>;
  onRoll: () => void;
  onChallenge: (cards: string[]) => void;
}) {
  const [picked, setPicked] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [talk, setTalk] = useState(false); // table talk: to the party, not the DM
  const input = useRef<HTMLTextAreaElement>(null);
  const play = state.play!;
  const check = play.pending_check;
  const ch = play.challenge;
  const inCombat = play.mode === "combat";

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    const said = text.trim();
    if (!said || busy) return;
    setText("");
    const ok = talk && onChat ? await onChat(said) : await onSay(said);
    if (!ok) setText(said); // keep what they wrote if the DM couldn't answer
    input.current?.focus();
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  if (inCombat) {
    return (
      <div className="composer">
        <p className="muted composer-note">
          You're in a fight. Play your cards above.
        </p>
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  if (ch) {
    const sum = ch.hand.filter((c) => picked.includes(c.uid)).reduce((a, c) => a + c.points, 0);
    const toggle = (uid: string) =>
      setPicked((p) => (p.includes(uid) ? p.filter((u) => u !== uid) : p.length < ch.play ? [...p, uid] : p));
    return (
      <div className="composer challenge">
        <div className="check-call">
          <div>
            <strong>
              {ch.label} challenge: {ch.score} of {ch.target}
            </strong>
            <span className="muted">
              {" "}
              to {ch.reason} · round {ch.round} of {ch.rounds} · failing costs {ch.stake.text}
              {ch.mode !== "normal" && ` · ${ch.mode}`}
            </span>
          </div>
        </div>
        <p className="muted small">
          Play {ch.play === 1 ? "one card" : `up to ${ch.play} cards`} a round. {ch.ability} cards count their full value; cards of the same kind count 1.
          Each round also adds 0-7 luck{ch.mode === "advantage" ? " (never 0 with advantage)" : ch.mode === "disadvantage" ? " (never 7 with disadvantage)" : ""}.
        </p>
        <ul className="challenge-hand" aria-label="Your hand">
          {ch.hand.map((c) => (
            <li key={c.uid}>
              <button
                type="button"
                className={`challenge-card${c.points >= 2 ? " strong" : c.points === 0 ? " weak" : ""}`}
                aria-pressed={picked.includes(c.uid)}
                onClick={() => toggle(c.uid)}
                disabled={!!busy}
              >
                <span className="card-name">{c.name}</span>
                <span className="num">+{c.points}</span>
                <span className="muted small">{c.ability || "no ability"}</span>
              </button>
            </li>
          ))}
        </ul>
        {ch.log.length > 0 && (
          <p className="muted small">
            {ch.log.map((l) => `Round ${l.round}: +${l.points}${l.luck ? ` (luck ${l.luck})` : ""}`).join(" · ")}
          </p>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={!!busy}
          onClick={() => {
            onChallenge(picked);
            setPicked([]);
          }}
        >
          {picked.length ? `Play ${picked.length} card${picked.length > 1 ? "s" : ""} (+${sum})` : "Play nothing this round"}
        </button>
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  return (
    <form className="composer" onSubmit={submit}>
      {check && (
        <div className="check-call">
          <div>
            <strong>
              {check.name && check.hero !== state.character?.id ? `${check.name}'s ` : ""}
              {check.label} check, DC {check.dc}
            </strong>
            <span className="muted">
              {" "}
              to {check.reason} · {check.name && check.hero !== state.character?.id ? "their" : "your"} bonus {signed(check.modifier)}
              {check.mode !== "normal" && ` · ${check.mode}`}
              {check.target !== undefined && ` · reach ${check.target}`}
              {check.stake && ` · failing costs ${check.stake.text}`}
            </span>
          </div>
          <button type="button" className="btn btn-primary" onClick={onRoll} disabled={!!busy}>
            Take it on with your deck
          </button>
        </div>
      )}
      {!check && play.suggestions.length > 0 && (
        <div className="suggestions" aria-label="Ideas">
          {play.suggestions.map((s) => (
            <button key={s} type="button" className="chip" onClick={() => setText(s)} disabled={!!busy}>
              {s}
            </button>
          ))}
        </div>
      )}
      {error && <div className="error">{error}</div>}
      <div className="say">
        <label className="sr-only" htmlFor="say">
          What do you do?
        </label>
        <textarea
          id="say"
          ref={input}
          rows={2}
          value={text}
          placeholder={
            talk
              ? "A word to the party. The DM hears it but won't answer."
              : check
                ? "Or do something else instead…"
                : "What do you do? Speak in quotes to talk to someone."
          }
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          disabled={!!busy}
        />
        <button className="btn btn-primary" disabled={!!busy || !text.trim()}>
          {talk ? "Say" : "Send"}
        </button>
      </div>
      {onChat && (
        <label className="talk-toggle small">
          <input type="checkbox" checked={talk} onChange={(e) => setTalk(e.target.checked)} /> Table talk: speak to the party, not the DM
        </label>
      )}
    </form>
  );
}

export function HpBar({ hp, max, label }: { hp: number; max: number; label?: string }) {
  const pct = Math.max(0, Math.min(100, (hp / max) * 100));
  const tone = pct <= 25 ? "low" : pct <= 50 ? "mid" : "high";
  return (
    <div className={`hp-bar ${tone}`} role="meter" aria-valuemin={0} aria-valuemax={max} aria-valuenow={hp} aria-label={label ?? "Hit points"}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

export function CharacterPanel({
  worldId,
  pc,
  day,
  clock,
  leveling,
  titles,
  wanted,
  upkeep,
}: {
  worldId: string;
  pc: Character;
  day: number;
  clock?: WorldClock;
  leveling: Leveling | null;
  titles: Title[];
  wanted: Wanted[];
  upkeep?: PlayState["upkeep"];
}) {
  return (
    <div className="pc-panel">
      <div className="kind" title="The world's clock: a day passes for every hour of real time while anyone is here">
        Day {day}
        {clock?.part ? ` · ${clock.part}, ${clock.time}` : ""}
      </div>
      <h2>
        <a href={`#/world/${worldId}/characters/${pc.id}`}>{pc.name}</a>
      </h2>
      <p className="muted small">
        Level {pc.level} {pc.race.name} {pc.class.name}
        {pc.subclass ? ` (${pc.subclass.name})` : ""}
      </p>
      {titles.length > 0 && <p className="pc-title">{titles[0].title}</p>}
      {wanted.length > 0 && (
        <p className="pc-wanted small">Wanted by {wanted.map((w) => w.name).join(", ")}</p>
      )}
      <div className="hp-line num">
        <span>
          <strong>{pc.hp}</strong>/{pc.max_hp} HP
        </span>
      </div>
      <HpBar hp={pc.hp} max={pc.max_hp} />
      <dl className="facts num">
        <dt>Armor class</dt>
        <dd>{pc.armor_class}</dd>
        <dt>{upkeep?.coin && upkeep.coin !== "gold" ? upkeep.coin[0].toUpperCase() + upkeep.coin.slice(1) : "Gold"}</dt>
        <dd>{pc.gold}</dd>
        {upkeep && (
          <>
            <dt>Upkeep</dt>
            <dd
              className={`upkeep ${upkeep.net > 0 ? "gain" : upkeep.net < 0 ? "loss" : ""}`}
              title={
                (upkeep.lines.length
                  ? upkeep.lines.map((l) => `${l.amount > 0 ? "+" : ""}${l.amount} ${l.label}`).join("\n")
                  : upkeep.note) + `\nRations: ${upkeep.rations} a travel day`
              }
            >
              {upkeep.net > 0 ? "+" : ""}
              {upkeep.net} a day
            </dd>
            <dt>Food</dt>
            <dd
              className={upkeep.days_of_food === 0 ? "upkeep loss" : ""}
              title={`Each travel day the party eats ${upkeep.rations} ration${upkeep.rations === 1 ? "" : "s"}. Without food, the hungry forage, and a failed Survival check leaves them Hungry (10% less max HP each, up to 3) until a long rest with food.`}
            >
              {upkeep.rations_held ?? 0} rations · {upkeep.days_of_food ?? 0} days on the road
              {upkeep.hungry ? <span className="hungry"> · Hungry {upkeep.hungry}</span> : null}
            </dd>
          </>
        )}
        <dt>Experience</dt>
        <dd>
          {pc.xp}
          {leveling?.xp_next ? ` / ${leveling.xp_next}` : ""} XP
        </dd>
      </dl>
      <ResourceLine res={pc.resources} />
    </div>
  );
}

export function LootShares({ state, worldId, onState }: { state: PlayState; worldId: string; onState: (s: PlayState) => void }) {
  const shares = state.play?.loot ?? [];
  const me = state.character?.id ?? "";
  if (!shares.length) return null;
  const claim = (id: string, choice: "need" | "pass") =>
    api
      .claimLoot(worldId, id, choice)
      .then(onState)
      .catch(() => {});
  return (
    <section className="loot-shares" aria-label="Spoils to share">
      <h3 className="side-head">Spoils to share</h3>
      <p className="muted small">Say need or pass. Those who need it roll; the highest takes it.</p>
      <ul>
        {shares.map((l) => (
          <li key={l.id}>
            <span className="party-name">{l.item.name}</span>
            {l.claims[me] ? (
              <span className="muted small"> You said {l.claims[me]}.</span>
            ) : (
              <span className="row">
                <button className="btn btn-small" onClick={() => claim(l.id, "need")}>
                  Need
                </button>
                <button className="btn btn-small" onClick={() => claim(l.id, "pass")}>
                  Pass
                </button>
              </span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}


/** On the road: where the party is along the way, and the seconds left. Calls onArrive
 * once when the time is up. */
export function RoadBar({ journey, busy, onArrive }: { journey: Journey; busy: boolean; onArrive: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  const [endAt] = useState(() => Date.now() + journey.left * 1000);
  const total = Math.max(1, journey.left / Math.max(0.001, 1 - journey.progress));
  const fired = useRef(false);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, []);
  const left = Math.max(0, (endAt - now) / 1000);
  useEffect(() => {
    if (left <= 0 && !busy && !fired.current) {
      fired.current = true;
      onArrive();
    }
  }, [left, busy, onArrive]);
  const done = journey.progress >= 1 ? 1 : Math.min(1, 1 - left / total);
  return (
    <div className="notice road-bar" aria-live="polite">
      <strong>On the road</strong>{" "}
      <span className="muted">
        {journey.days} {journey.days === 1 ? "day" : "days"} of travel
        {left > 0 ? `, ${Math.ceil(left)} seconds to go` : ", arriving…"}
      </span>
      <div className="road-track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(done * 100)}>
        <span style={{ width: `${Math.round(done * 100)}%` }} />
      </div>
    </div>
  );
}
