import { useEffect, useState } from "react";
import { api, type AppSettings, type ArtBench, type LLMStatus, type ModelProfile, type Reasoning, type Thinking, type ThinkingJob } from "../api";

function ModelPicker({
  id,
  label,
  hint,
  profile,
  status,
  onChange,
}: {
  id: string;
  label: string;
  hint: string;
  profile: ModelProfile;
  status: LLMStatus | null;
  onChange: (p: ModelProfile) => void;
}) {
  const role = id === "worldgen" ? "worldgen" : "dm";
  const resolved = status?.profiles[role]?.resolved;
  const keys = status?.models.map((m) => m.key) ?? [];
  return (
    <fieldset className="field plain">
      <legend>{label}</legend>
      <span className="hint">{hint}</span>
      <input
        id={`${id}-model`}
        type="text"
        list={`${id}-models`}
        value={profile.model}
        onChange={(e) => onChange({ ...profile, model: e.target.value })}
        aria-label={`${label} model key`}
      />
      <datalist id={`${id}-models`}>
        {keys.map((k) => (
          <option key={k} value={k} />
        ))}
      </datalist>
      {status?.reachable && status.mode === "lmstudio" && (
        <span className={resolved ? "hint" : "hint error"}>
          {resolved ? `Uses ${resolved}` : "No downloaded model matches this name. Pick one from the list."}
        </span>
      )}
      {!!status?.profiles[role]?.always_thinks && (
        <span className="hint error">
          This model thinks before every answer (about {status.profiles[role].always_thinks} tokens a reply) and LM Studio won't let the game turn that off. The game leaves room for it, but every reply waits for the thinking. To stop it, set the model's prompt template to ChatML in LM Studio (Developer, Inference, Prompt Template), or pick a model that takes "Off" below.
        </span>
      )}
      <div className="field-row">
        <div className="field">
          <label htmlFor={`${id}-ctx`}>Context length</label>
          <input id={`${id}-ctx`} type="number" min={1024} step={1024} value={profile.context_length} onChange={(e) => onChange({ ...profile, context_length: Number(e.target.value) })} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-temp`}>Creativity (temperature)</label>
          <input id={`${id}-temp`} type="number" min={0} max={2} step={0.05} value={profile.temperature} onChange={(e) => onChange({ ...profile, temperature: Number(e.target.value) })} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-max`}>Longest reply (tokens)</label>
          <input id={`${id}-max`} type="number" min={64} step={64} value={profile.max_tokens} onChange={(e) => onChange({ ...profile, max_tokens: Number(e.target.value) })} />
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-reasoning`}>Thinking before answering</label>
        <select id={`${id}-reasoning`} value={profile.reasoning} onChange={(e) => onChange({ ...profile, reasoning: e.target.value as Reasoning })}>
          <option value="off">Off (fastest)</option>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
          <option value="on">On</option>
          <option value="auto">LM Studio's default</option>
        </select>
        <span className="hint">
          Thinking can make answers more careful but takes far longer: in testing, Gemma 4 spent most of its tokens on it. If the model doesn't support a setting, LM Studio's default is used.
        </span>
      </div>
    </fieldset>
  );
}

export function Settings() {
  const [s, setS] = useState<AppSettings | null>(null);
  const [status, setStatus] = useState<LLMStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const check = async () => {
    setChecking(true);
    try {
      setStatus(await api.llmStatus());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    api.settings().then(setS).catch((e) => setError(e.message));
    check();
  }, []);

  if (!s) return <div className="page muted">{error ?? "Loading settings…"}</div>;
  const llm = s.llm;
  const setLlm = (patch: Partial<AppSettings["llm"]>) => {
    setSaved(false);
    setS({ ...s, llm: { ...llm, ...patch } });
  };
  const server = s.server;
  const setServer = (patch: Partial<AppSettings["server"]>) => {
    setSaved(false);
    setS({ ...s, server: { ...server, ...patch } });
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      setS(await api.saveSettings(s));
      setSaved(true);
      check();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div className="page">
      <div className="measure">
        <h1>Settings</h1>
        <section>
          <h2>LM Studio</h2>
          {status === null && <p className="muted">Checking the connection…</p>}
          {status?.mode === "fake" && <p className="status-note">Using the built-in test model. LM Studio isn't used.</p>}
          {status?.mode === "lmstudio" && status.reachable && (
            <p className="status-note">
              Connected. {status.models.length} model{status.models.length === 1 ? "" : "s"} downloaded
              {status.models.some((m) => m.loaded) ? `, ${status.models.filter((m) => m.loaded).map((m) => m.key).join(", ")} loaded now` : ""}.
            </p>
          )}
          {status?.mode === "lmstudio" && !status.reachable && <div className="error">{status.error}</div>}
          <button className="btn" type="button" onClick={check} disabled={checking}>
            {checking ? "Checking…" : "Check connection"}
          </button>
        </section>

        <form className="form section" onSubmit={save}>
          <div className="field">
            <label htmlFor="url">Server address</label>
            <input id="url" type="url" value={llm.base_url} onChange={(e) => setLlm({ base_url: e.target.value })} />
            <span className="hint">Shown in LM Studio's Developer tab. Usually http://localhost:1234.</span>
          </div>
          <ModelPicker
            id="worldgen"
            label="World-building model"
            hint="Writes worlds, lore and maps. A larger model gives richer worlds."
            profile={llm.worldgen}
            status={status}
            onChange={(p) => setLlm({ worldgen: p })}
          />
          <ModelPicker
            id="dm"
            label="Dungeon Master model"
            hint="Runs the game while you play. A faster model keeps replies snappy."
            profile={llm.dm}
            status={status}
            onChange={(p) => setLlm({ dm: p })}
          />
          <label className="choice-line">
            <input type="checkbox" checked={llm.two_machines ?? false} onChange={(e) => setLlm({ two_machines: e.target.checked })} /> Two
            machines: the two models run on separate hardware (LM Studio's LM Link, or two graphics cards)
          </label>
          {llm.two_machines ? (
            <p className="hint">
              Both models stay loaded and answer at the same time. World creation, the world editor and card pictures use the world model
              without holding up anyone's adventure, and the campaign journal is written by the world model so the DM is free for the next
              turn.
            </p>
          ) : null}
          <label className="choice-line">
            <input type="checkbox" checked={llm.manage_models} onChange={(e) => setLlm({ manage_models: e.target.checked })} />{" "}
            {llm.two_machines
              ? "Load models automatically when they're needed (neither is unloaded for the other)"
              : "Load and unload models automatically, so only one uses video memory at a time"}
          </label>
          <ParallelField value={llm.parallel ?? 1} onChange={(n) => setLlm({ parallel: n })} />
          <ThinkingFields
            thinking={llm.thinking}
            artModel={llm.art_model}
            onThinking={(t) => setLlm({ thinking: t })}
            onArtModel={(m) => setLlm({ art_model: m })}
          />
          <label className="choice-line">
            <input type="checkbox" checked={llm.fake} onChange={(e) => setLlm({ fake: e.target.checked })} /> Use the built-in test model
            instead of LM Studio (worlds will be nonsense)
          </label>
          <h2>Playing with friends</h2>
          <p className="hint">
            Friends join over Tailscale with an invite code from a world's Players tab. Start the game with host.bat so they can reach it.
          </p>
          <div className="field">
            <label htmlFor="max-players">Players online at once (you included)</label>
            <input
              id="max-players"
              type="number"
              min={1}
              max={16}
              value={server.max_players}
              disabled={server.lift_cap}
              onChange={(e) => setServer({ max_players: Math.max(1, Math.min(16, Number(e.target.value) || 1)) })}
            />
          </div>
          <label className="choice-line">
            <input type="checkbox" checked={server.lift_cap} onChange={(e) => setServer({ lift_cap: e.target.checked })} /> Experimental: no limit on
            players. Every extra player makes the DM slower for everyone.
          </label>
          <div className="field">
            <label htmlFor="action-window">In a party, the DM waits this long for everyone's actions (seconds)</label>
            <input
              id="action-window"
              type="number"
              min={5}
              max={300}
              value={server.action_window_s ?? 45}
              onChange={(e) => setServer({ action_window_s: Math.max(5, Math.min(300, Number(e.target.value) || 45)) })}
            />
          </div>
          <div className="field">
            <label htmlFor="turn-timer">In a fight with friends, each turn waits this long before the game plays it (seconds)</label>
            <input
              id="turn-timer"
              type="number"
              min={10}
              max={600}
              value={server.turn_timer_s ?? 60}
              onChange={(e) => setServer({ turn_timer_s: Math.max(10, Math.min(600, Number(e.target.value) || 60)) })}
            />
          </div>
          <div className="field">
            <label htmlFor="invite-days">Invite codes last (days)</label>
            <input
              id="invite-days"
              type="number"
              min={1}
              max={90}
              value={server.invite_days}
              onChange={(e) => setServer({ invite_days: Math.max(1, Math.min(90, Number(e.target.value) || 7)) })}
            />
          </div>
          <label className="choice-line">
            <input type="checkbox" checked={server.allow_lan} onChange={(e) => setServer({ allow_lan: e.target.checked })} /> Also let in people on
            my home network (not just Tailscale)
          </label>
          {error && <div className="error">{error}</div>}
          <div>
            <button className="btn btn-primary" type="submit">
              Save settings
            </button>{" "}
            {saved && <span className="status-note">Settings saved.</span>}
          </div>
        </form>
      </div>
    </div>
  );
}

/** How many DM requests go to LM Studio at once, with a button to measure what's fastest. */
function ParallelField({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  const [bench, setBench] = useState<Awaited<ReturnType<typeof api.llmBench>> | null>(null);
  const [running, setRunning] = useState(false);
  const measure = async () => {
    setRunning(true);
    setBench(null);
    try {
      setBench(await api.llmBench(4));
    } catch (e) {
      setBench({ rounds: [], error: (e as Error).message });
    } finally {
      setRunning(false);
    }
  };
  return (
    <div className="field">
      <label htmlFor="parallel">DM answers written at once</label>
      <span className="hint">
        With friends in different places, the DM can write for several of them side by side. LM Studio's "Max Concurrent Predictions"
        for the DM model must be at least this. Measure it first: some cards get faster overall, some don't.
      </span>
      <select id="parallel" value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {[1, 2, 3, 4].map((n) => (
          <option key={n} value={n}>
            {n === 1 ? "1 (one at a time)" : n}
          </option>
        ))}
      </select>{" "}
      <button type="button" className="btn" onClick={measure} disabled={running}>
        {running ? "Measuring (about a minute)…" : "Measure"}
      </button>
      {bench?.error && <span className="hint error">{bench.error}</span>}
      {bench && bench.rounds.length > 0 && (
        <span className="hint">
          {bench.rounds.map((r) => `${r.slots} at once: ${r.words_per_s} words/s in ${r.seconds}s`).join(" · ")}
          {bench.recommended && (
            <>
              {" "}
              · Best: {bench.recommended}{" "}
              {bench.recommended !== value && (
                <button type="button" className="btn btn-small" onClick={() => onChange(bench.recommended!)}>
                  Use {bench.recommended}
                </button>
              )}
            </>
          )}
        </span>
      )}
    </div>
  );
}

const JOBS: { job: ThinkingJob; label: string; hint: string }[] = [
  { job: "worldgen", label: "World creation", hint: "History, factions, places. Off is best: with thinking on, an Epic world took 7 hours instead of about 1. Thinking gets 3 times the reply tokens, so raise Context length too." },
  { job: "drafts", label: "Classes, abilities, subclasses", hint: "Rare drafts the code then balances." },
  { job: "names", label: "Names", hint: "Grind spots, materials: short text gains little from thinking." },
  { job: "art", label: "Card and foe pictures", hint: "In the background. Measure to let the checker decide." },
  { job: "play", label: "Live play", hint: "DM turns, scenes and fights: every second of thinking is a second of waiting." },
];
const THINKING: Thinking[] = ["model", "off", "low", "medium", "high", "on", "auto"];

/** Thinking per job, the artist, and a button that measures thinking for art. */
function ThinkingFields({
  thinking,
  artModel,
  onThinking,
  onArtModel,
}: {
  thinking: Record<ThinkingJob, Thinking>;
  artModel: "worldgen" | "dm" | "off";
  onThinking: (t: Record<ThinkingJob, Thinking>) => void;
  onArtModel: (m: "worldgen" | "dm" | "off") => void;
}) {
  const [bench, setBench] = useState<ArtBench | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const measure = async () => {
    setRunning(true);
    setBench(null);
    setError(null);
    try {
      const b = await api.artBench(20);
      setBench(b);
      onThinking({ ...thinking, art: b.chosen });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  };
  return (
    <fieldset className="field plain">
      <legend>Thinking, job by job</legend>
      <span className="hint">"Model" keeps the model's own setting above. Thinking makes answers slower, often by minutes.</span>
      {JOBS.map(({ job, label, hint }) => (
        <div className="field" key={job}>
          <label htmlFor={`think-${job}`}>{label}</label>
          <span className="hint">{hint}</span>
          <select
            id={`think-${job}`}
            value={thinking?.[job] ?? "model"}
            onChange={(e) => onThinking({ ...thinking, [job]: e.target.value as Thinking })}
          >
            {THINKING.map((t) => (
              <option key={t} value={t}>
                {t === "model" ? "the model's setting" : t}
              </option>
            ))}
          </select>
        </div>
      ))}
      <div className="field">
        <label htmlFor="art-model">Who draws the pictures</label>
        <span className="hint">
          The world model draws better, but on one 8 GB card it has to swap with the DM model, so it only draws after play has
          been quiet for a minute and a half. The DM model draws at once but more plainly. Off uses the hand-made library.
        </span>
        <select id="art-model" value={artModel} onChange={(e) => onArtModel(e.target.value as "worldgen" | "dm" | "off")}>
          <option value="worldgen">The world model</option>
          <option value="dm">The DM model</option>
          <option value="off">Nobody: library pictures only</option>
        </select>{" "}
        <button type="button" className="btn" onClick={measure} disabled={running || artModel === "off"}>
          {running ? "Drawing 40 pictures (several minutes)…" : "Measure thinking for art"}
        </button>
        {error && <span className="hint error">{error}</span>}
        {bench && (
          <span className="hint">
            {bench.results.map((r) => `${r.thinking}: ${r.passed} of ${r.passed + r.failed} usable in ${r.seconds}s`).join(" · ")} · Kept:{" "}
            {bench.chosen}
          </span>
        )}
      </div>
    </fieldset>
  );
}
