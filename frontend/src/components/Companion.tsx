// Your companion: who they are, how they feel about you, and finding one in town.
import { api, type Character, type PlayState } from "../api";
import { itemStats } from "./Gear";

export function mood(approval: number): string {
  if (approval >= 60) return "Devoted";
  if (approval >= 20) return "Friendly";
  if (approval >= -19) return "Neutral";
  if (approval >= -39) return "Uneasy";
  return "Unhappy";
}

export function ApprovalBar({ value, label = "Approval" }: { value: number; label?: string }) {
  // A meter centred on zero: green to the right, red to the left.
  const pct = Math.min(50, (Math.abs(value) / 100) * 50);
  return (
    <div className="approval" role="meter" aria-valuemin={-100} aria-valuemax={100} aria-valuenow={value} aria-label={label}>
      <span className={value >= 0 ? "pos" : "neg"} style={value >= 0 ? { left: "50%", width: `${pct}%` } : { right: "50%", width: `${pct}%` }} />
      <i aria-hidden="true" />
    </div>
  );
}

export function bondWord(value: number): string {
  if (value >= 50) return "close to";
  if (value >= 15) return "fond of";
  if (value >= -14) return "neutral toward";
  if (value >= -49) return "wary of";
  return "at odds with";
}

const DEED_WORDS: Record<string, string> = {
  quest: "finishing quests",
  boss: "felling great foes",
  delve: "clearing delves",
  bold: "the bold way",
  careful: "the careful way",
  kindness: "kind words earned",
  cruelty: "making enemies",
  lore: "new lore",
  wealth: "fat purses",
};

const deedList = (kinds: string[]) => kinds.map((k) => DEED_WORDS[k] ?? k).join(", ");

export function CompanionCard({
  worldId,
  c,
  others = [],
  canPart,
  onState,
}: {
  worldId: string;
  c: Character;
  others?: Character[];
  canPart: boolean;
  onState: (s: PlayState) => void;
}) {
  const info = c.companion!;
  const hpPct = Math.max(0, Math.min(100, (c.hp / c.max_hp) * 100));
  return (
    <div className="companion-card">
      <div className="kind">Companion</div>
      <h3>
        <a href={`#/world/${worldId}/characters/${c.id}`}>{c.name}</a>
      </h3>
      <p className="muted small">
        {c.race.name} {c.class.name}{c.subclass ? ` (${c.subclass.name})` : ""} · {c.alignment}
      </p>
      <div className="hp-line num small">
        {c.hp}/{c.max_hp} HP · AC {c.armor_class}
      </div>
      <div className={`hp-bar ${hpPct <= 25 ? "low" : hpPct <= 50 ? "mid" : "high"}`}>
        <span style={{ width: `${hpPct}%` }} />
      </div>
      <div className="mood-line">
        <span className={`mood ${info.approval < -39 ? "bad" : ""}`}>{mood(info.approval)}</span>
        <span className="muted small num">{info.approval > 0 ? `+${info.approval}` : info.approval}</span>
      </div>
      <ApprovalBar value={info.approval} />
      {others.map((o) => {
        const bond = info.bonds?.[o.id] ?? 0;
        return (
          <p key={o.id} className={`small companion-bond${bond <= -50 ? " bad" : ""}`}>
            {bondWord(bond).replace(/^./, (x) => x.toUpperCase())} {o.name}
          </p>
        );
      })}
      <p className="small companion-goal">
        <span className="muted">Wants to </span>
        {info.goal.replace(/^to\s+/i, "")}
      </p>
      {c.deeds && (
        <p className="small muted">
          Likes {deedList(c.deeds.likes) || "little"}
          {c.deeds.dislikes.length ? `; hates ${deedList(c.deeds.dislikes)}` : ""}.
        </p>
      )}
      <p className="small muted">
        {c.bond_card
          ? `Lends you a ${c.bond_card} bond card in fights.`
          : "Lends a bond card once Friendly (20+)."}
      </p>
      {canPart && (
        <button
          className="btn btn-quiet small"
          title="Leave them at camp: needs camp today or a settlement"
          onClick={() => api.bench(worldId, c.id, true).then(onState).catch((e) => window.alert((e as Error).message))}
        >
          Leave at camp
        </button>
      )}
      {canPart && (
        <button
          className="btn btn-quiet small"
          onClick={() => {
            if (window.confirm(`Part ways with ${c.name}? They won't come back.`)) api.partWays(worldId, c.id).then(onState);
          }}
        >
          Part ways
        </button>
      )}
    </div>
  );
}

export function Recruit({
  worldId,
  state,
  busy,
  onRun,
  onClose,
}: {
  worldId: string;
  state: PlayState;
  busy: string | null;
  onRun: (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;
  onClose: () => void;
}) {
  const c = state.candidate;
  const find = () => onRun("Asking around town…", () => api.findCompanion(worldId));

  return (
    <div className="gear-view recruit">
      <header className="gear-head">
        <div>
          <h2>Looking for a companion</h2>
          <p className="muted">Ask around and someone may offer to travel with you. They have their own goals and opinions.</p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {!c && (
        <p>
          <button className="btn btn-primary" onClick={find} disabled={!!busy}>
            {busy ? busy : "Ask around"}
          </button>
        </p>
      )}
      {c && c.companion && (
        <article className="candidate">
          <h3>{c.name}</h3>
          <p className="muted">
            {c.pronouns ? `${c.pronouns} · ` : ""}
            {c.race.name} {c.class.name}{c.subclass ? ` (${c.subclass.name})` : ""} · {c.alignment}
          </p>
          <blockquote className="pitch">{c.companion.pitch}</blockquote>
          <div className="candidate-cols">
            <div>
              <p>{c.appearance}</p>
              <p>{c.personality}</p>
              <p className="muted small">Talks: {c.companion.voice}</p>
            </div>
            <dl className="facts">
              <dt>Wants to</dt>
              <dd>{c.companion.goal.replace(/^to\s+/i, "")}</dd>
              <dt>Approves of</dt>
              <dd>{c.companion.likes.join("; ")}</dd>
              <dt>Can't stand</dt>
              <dd>{c.companion.dislikes.join("; ")}</dd>
              <dt>Hit points</dt>
              <dd className="num">{c.max_hp}</dd>
              <dt>Armor class</dt>
              <dd className="num">{c.armor_class}</dd>
              <dt>Fights with</dt>
              <dd>
                {c.inventory
                  .filter((i) => i.equipped && i.kind === "weapon")
                  .map((i) => `${i.name} (${itemStats(i)})`)
                  .join(", ") || "bare hands"}
              </dd>
            </dl>
          </div>
          <div className="recruit-actions">
            <button className="btn btn-primary" disabled={!!busy} onClick={() => onRun("…", () => api.recruit(worldId)).then((ok) => ok && onClose())}>
              Invite {c.name} along
            </button>
            <button className="btn" disabled={!!busy} onClick={find}>
              {busy ? busy : "Look for someone else"}
            </button>
            <button className="btn btn-quiet" disabled={!!busy} onClick={() => onRun("…", () => api.partWays(worldId))}>
              Not now
            </button>
          </div>
        </article>
      )}
    </div>
  );
}

export function Benched({
  worldId,
  list,
  disabled,
  onState,
}: {
  worldId: string;
  list: Character[];
  disabled: boolean;
  onState: (s: PlayState) => void;
}) {
  if (!list.length) return null;
  return (
    <div className="companion-card">
      <div className="kind">Waiting at camp</div>
      {list.map((c) => (
        <p key={c.id} className="small">
          <strong>{c.name}</strong> <span className="muted">· {mood(c.companion!.approval)}</span>{" "}
          <button
            className="btn btn-quiet small"
            disabled={disabled}
            onClick={() => api.bench(worldId, c.id, false).then(onState).catch((e) => window.alert((e as Error).message))}
          >
            Call back
          </button>
        </p>
      ))}
    </div>
  );
}
