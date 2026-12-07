import { useEffect, useState } from "react";
import { api, type AppSettings, type LLMStatus, type ModelProfile, type Reasoning } from "../api";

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
            <input type="checkbox" checked={llm.manage_models} onChange={(e) => setLlm({ manage_models: e.target.checked })} /> Load and unload
            models automatically, so only one uses video memory at a time
          </label>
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
