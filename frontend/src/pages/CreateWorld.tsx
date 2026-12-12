import { useEffect, useState } from "react";
import { api, type AddOnInfo, type FogSharing, type RebuildOptions, type WorldSettings } from "../api";
import { Chronicle, useJob } from "../components/Chronicle";
import { KeepParts, keepAll, settled, type Choices as KeepChoices } from "../components/KeepParts";
import { go } from "../router";

const DEFAULTS: WorldSettings = {
  prompt: "",
  genre: "high fantasy",
  tone: "adventurous",
  magic_level: "medium",
  tech_level: "medieval",
  world_size: "medium",
  race_count: null,
  faction_count: null,
  content_rating: "teen",
  ruleset: "5e_like",
  npcs_per_settlement: null,
  notes: "",
  seed: null,
  world_pace: "normal",
  fog_sharing: "party_guild",
  offscreen_fall: false,
  skills: "standard",
  skill_pace: 1,
  review_steps: true,
  invented_statuses: true,
  addons: [],
  continents: 1,
};

const EXAMPLES = [
  "A drowned empire whose last cities float on the backs of sleeping leviathans.",
  "A frontier of iron railroads pushing into forests where old gods still walk.",
  "Seven kingdoms locked in an endless winter after the sun was stolen.",
];

function Choices<T extends string>({
  name,
  value,
  options,
  onChange,
}: {
  name: string;
  value: T;
  options: [T, string][];
  onChange: (v: T) => void;
}) {
  return (
    <div className="choices">
      {options.map(([v, label]) => (
        <label className="choice" key={v}>
          <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} />
          <span>{label}</span>
        </label>
      ))}
    </div>
  );
}

export function CreateWorld({ rebuildFrom }: { rebuildFrom?: string } = {}) {
  const [s, setS] = useState<WorldSettings>(DEFAULTS);
  // Rebuilding: the old world's parts, what to keep of each, and notes on keeps that can't stand.
  const [old, setOld] = useState<RebuildOptions | null>(null);
  const [keep, setKeep] = useState<KeepChoices>({});
  const [notes, setNotes] = useState<string[]>([]);
  useEffect(() => {
    if (!rebuildFrom) return;
    api
      .rebuildOptions(rebuildFrom)
      .then((o) => {
        setOld(o);
        setS({ ...DEFAULTS, ...o.settings, review_steps: true });
        setKeep(keepAll(o.parts));
      })
      .catch((e) => setError((e as Error).message));
  }, [rebuildFrom]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [worldId, setWorldId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [addons, setAddons] = useState<AddOnInfo[]>([]);
  useEffect(() => {
    api
      .worldOptions()
      .then((o) => setAddons(o.addons))
      .catch(() => undefined);
  }, []);
  const { job } = useJob(jobId, (j) => {
    if (j.status === "done") go(`/world/${j.world_id}`);
  });

  const set = <K extends keyof WorldSettings>(k: K, v: WorldSettings[K]) => setS((cur) => ({ ...cur, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (rebuildFrom && old) {
        const { world_id, job_id, notes } = await api.rebuildWorld(rebuildFrom, s, settled(old.parts, keep));
        setNotes(notes);
        setWorldId(world_id);
        setJobId(job_id);
      } else {
        const { world_id, job_id } = await api.createWorld(s);
        setWorldId(world_id);
        setJobId(job_id);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const resume = async () => {
    if (!worldId) return;
    setError(null);
    try {
      const { job_id } = await api.resumeWorld(worldId);
      setJobId(job_id);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const generating = job && (job.status === "running" || job.status === "pending");
  const locked = busy || !!generating || job?.status === "done";

  return (
    <div className="page">
      <div className="wide create">
        <form className="form" onSubmit={submit}>
          {rebuildFrom ? (
            <div>
              <h1>Rebuild {old?.name || "a world"}</h1>
              <p className="lede">
                Choose what to keep. Everything else is made again around it, in a new world that starts fresh: no heroes, no story, nothing
                that happened in play. The old world stays as it is.
              </p>
            </div>
          ) : (
            <div>
              <h1>Create a world</h1>
              <p className="lede">Describe the world you want to play in. The model fills in its history, peoples, places and people from your idea.</p>
            </div>
          )}
          {rebuildFrom && !old && !error && <p className="muted">Reading the world…</p>}
          {rebuildFrom && old && (
            <fieldset className="field" disabled={locked}>
              <legend>What to keep</legend>
              <KeepParts parts={old.parts} choices={keep} onChange={setKeep} />
            </fieldset>
          )}
          {rebuildFrom && old && <h2 className="keep-settings">The new world's settings</h2>}
          <fieldset className="form plain" disabled={locked || (!!rebuildFrom && !old)}>
            <div className="field">
              <label htmlFor="prompt">Your idea</label>
              <textarea
                id="prompt"
                required
                minLength={3}
                maxLength={4000}
                value={s.prompt}
                placeholder={EXAMPLES[0]}
                onChange={(e) => set("prompt", e.target.value)}
              />
              <span className="hint">
                A sentence is enough. Try{" "}
                {EXAMPLES.slice(1).map((ex, i) => (
                  <span key={i}>
                    <button type="button" className="link-btn" onClick={() => set("prompt", ex)}>
                      {ex.split(" ").slice(0, 5).join(" ")}…
                    </button>
                    {i === 0 ? " or " : "."}
                  </span>
                ))}
              </span>
            </div>

            <div className="field-row">
              <div className="field">
                <label htmlFor="genre">Genre</label>
                <input id="genre" type="text" value={s.genre} onChange={(e) => set("genre", e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="tone">Tone</label>
                <input id="tone" type="text" value={s.tone} onChange={(e) => set("tone", e.target.value)} placeholder="grim, heroic, whimsical…" />
              </div>
            </div>

            <fieldset className="field">
              <legend>World size</legend>
              <Choices
                name="size"
                value={s.world_size}
                onChange={(v) => set("world_size", v)}
                options={[
                  ["small", "Small: 6 regions, 12 towns, 12 dungeons and ruins"],
                  ["medium", "Medium: 9 regions, 20 towns, 20 dungeons and ruins"],
                  ["large", "Large: 12 regions, 30 towns, 30 dungeons and ruins"],
                  ["huge", "Huge: 16 regions, 45 towns, 45 dungeons and ruins"],
                  ["epic", "Epic: 20 regions, 60 towns, 60 dungeons and ruins"],
                ]}
              />
              <div className="field continents">
                <label htmlFor="continents">Continents</label>
                <select id="continents" value={s.continents ?? 1} onChange={(e) => set("continents", Number(e.target.value))}>
                  {[1, 2, 3, 4, 5, 6].map((n) => (
                    <option key={n} value={n}>
                      {n === 1 ? "One" : n}
                    </option>
                  ))}
                </select>
                <span className="hint">
                  Each continent is this size. You start playing on the first; the rest are built in the background while you play, with sea
                  between them.
                </span>
              </div>
              {(s.continents ?? 1) > 1 && (
                <div className="field continents">
                  <label htmlFor="endgame">Endgame continents</label>
                  <select
                    id="endgame"
                    value={Math.min(s.endgame_continents ?? 0, (s.continents ?? 1) - 1)}
                    onChange={(e) => set("endgame_continents", Number(e.target.value))}
                  >
                    {[0, 1, 2]
                      .filter((n) => n < (s.continents ?? 1))
                      .map((n) => (
                        <option key={n} value={n}>
                          {n === 0 ? "None" : n}
                        </option>
                      ))}
                  </select>
                  <span className="hint">
                    Levels by continent:{" "}
                    {continentLevels(s.continents ?? 1, Math.min(s.endgame_continents ?? 0, (s.continents ?? 1) - 1))
                      .map(([lo, hi], i) => `${i === 0 ? "start" : i + 1} ${lo}-${hi}${lo > 100 ? " (Endgame)" : ""}`)
                      .join(", ")}
                    . Endgame lands run past the hero cap of 100 and need more card power; their gear is stronger.
                  </span>
                </div>
              )}
              {(s.world_size === "huge" || s.world_size === "epic") && (
                <span className="hint">Bigger worlds take a good deal longer to create: expect an hour or more on a local model.</span>
              )}
            </fieldset>

            <fieldset className="field">
              <legend>Base rules</legend>
              <Choices
                name="ruleset"
                value={s.ruleset}
                onChange={(v) => set("ruleset", v)}
                options={[
                  ["5e_like", "Close to 5th edition"],
                  ["homebrew", "Simplified d20"],
                  ["narrative", "Story first, light dice"],
                ]}
              />
            </fieldset>

            {addons.length > 0 && (
              <fieldset className="field">
                <legend>Add-on rules</legend>
                <div className="addons">
                  {addons.map((a) => (
                    <div key={a.id}>
                    <label className={`check-row${a.ready ? "" : " soon"}`}>
                      <input
                        type="checkbox"
                        disabled={!a.ready}
                        checked={!!s.addons?.includes(a.id)}
                        onChange={(e) =>
                          set("addons", e.target.checked ? [...(s.addons ?? []), a.id] : (s.addons ?? []).filter((x) => x !== a.id))
                        }
                      />
                      <span>
                        <strong>{a.label}</strong>
                        {!a.ready && <em className="soon-tag"> coming soon</em>} {a.text}
                      </span>
                    </label>
                    {a.id === "free_rein" && s.addons?.includes("free_rein") && (
                    <label className="check-row sub-check">
                      <input type="checkbox" checked={!!s.second_opinion} onChange={(e) => set("second_opinion", e.target.checked)} />
                      <span>
                        <strong>Second opinion.</strong> After the game's checks pass, the DM model looks the numbers over too and can
                        suggest changes (kept only if they pass the same checks). Free rein worlds take a few minutes longer to make.
                      </span>
                    </label>
                  )}
                    </div>
                  ))}
                </div>
              </fieldset>
            )}

            <fieldset className="field">
              <legend>Magic</legend>
              <Choices
                name="magic"
                value={s.magic_level}
                onChange={(v) => set("magic_level", v)}
                options={[
                  ["none", "None"],
                  ["low", "Rare"],
                  ["medium", "Present"],
                  ["high", "Everywhere"],
                ]}
              />
            </fieldset>

            <label className="check-row">
              <input type="checkbox" checked={!!s.review_steps} onChange={(e) => set("review_steps", e.target.checked)} />
              <span>
                <strong>Review each step.</strong> Creation pauses after each step so you can look it over, edit it, have parts rewritten or
                redo it before going on. Turn it off to let the whole world build on its own.
              </span>
            </label>

            <details className="more">
              <summary>More options</summary>
              <div className="form">
                <div className="field-row">
                  <div className="field">
                    <label htmlFor="tech">Technology</label>
                    <select id="tech" value={s.tech_level} onChange={(e) => set("tech_level", e.target.value)}>
                      {["stone age", "bronze age", "medieval", "renaissance", "industrial", "modern", "futuristic"].map((t) => (
                        <option key={t} value={t}>
                          {t[0].toUpperCase() + t.slice(1)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="rating">Content</label>
                    <select id="rating" value={s.content_rating} onChange={(e) => set("content_rating", e.target.value as WorldSettings["content_rating"])}>
                      <option value="family">Family friendly</option>
                      <option value="teen">Teen</option>
                      <option value="mature">Mature</option>
                    </select>
                  </div>
                </div>
                <div className="field-row">
                  <div className="field">
                    <label htmlFor="races">Peoples</label>
                    <input
                      id="races"
                      type="number"
                      min={1}
                      max={20}
                      placeholder="By world size"
                      value={s.race_count ?? ""}
                      onChange={(e) => set("race_count", e.target.value === "" ? null : Number(e.target.value))}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="factions">Factions</label>
                    <input
                      id="factions"
                      type="number"
                      min={1}
                      max={20}
                      placeholder="By world size"
                      value={s.faction_count ?? ""}
                      onChange={(e) => set("faction_count", e.target.value === "" ? null : Number(e.target.value))}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="npcs">Characters per town</label>
                    <input
                      id="npcs"
                      type="number"
                      min={1}
                      max={8}
                      placeholder="By town size"
                      value={s.npcs_per_settlement ?? ""}
                      onChange={(e) => set("npcs_per_settlement", e.target.value === "" ? null : Number(e.target.value))}
                    />
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="pace">How much happens in the world each day</label>
                  <select id="pace" value={s.world_pace} onChange={(e) => set("world_pace", e.target.value as WorldSettings["world_pace"])}>
                    <option value="still">Nothing: the world waits for you</option>
                    <option value="slow">A little</option>
                    <option value="normal">A fair amount</option>
                    <option value="fast">A lot: wars, plagues and feuds come often</option>
                  </select>
                  <span className="hint">Each game day (an hour of real time), factions act, towns prosper or suffer, raids come, and news spreads.</span>
                </div>
                <div className="field">
                  <label htmlFor="fog">Who shares the map a hero uncovers</label>
                  <select id="fog" value={s.fog_sharing ?? "party_guild"} onChange={(e) => set("fog_sharing", e.target.value as FogSharing)}>
                    <option value="party_guild">Their party and guild</option>
                    <option value="everyone">Every hero in the world</option>
                  </select>
                </div>
                <label className="check-row">
                  <input type="checkbox" checked={!!s.offscreen_fall} onChange={(e) => set("offscreen_fall", e.target.checked)} />
                  <span>
                    <strong>Towns can fall and people can die while you're away.</strong> A town under siege can be razed, and named
                    characters can die in wars and plagues. Never where you are, never your companions, and never someone whose quest you're on.
                  </span>
                </label>
                <label className="check-row">
                  <input type="checkbox" checked={s.invented_statuses !== false} onChange={(e) => set("invented_statuses", e.target.checked)} />
                  <span>
                    <strong>Invented statuses.</strong> The AI invents this world's own poisons, curses and blessings from the game's
                    kit of parts, and they replace the plain ones in fights. The game checks and prices each one. Off keeps the game's own.
                  </span>
                </label>
                <div className="field-row">
                  <div className="field">
                    <label htmlFor="skillset">Skills</label>
                    <select id="skillset" value={s.skills} onChange={(e) => set("skills", e.target.value as WorldSettings["skills"])}>
                      <option value="standard">The standard twelve (Mining, Fishing, Smithing…)</option>
                      <option value="generated">Made for this world by the AI</option>
                    </select>
                    <span className="hint">Made-for-this-world skills work the same way, with names and flavour that fit.</span>
                  </div>
                  <div className="field">
                    <label htmlFor="skillpace">Skill training speed</label>
                    <select id="skillpace" value={s.skill_pace} onChange={(e) => set("skill_pace", Number(e.target.value))}>
                      <option value={0.5}>Slow (half XP)</option>
                      <option value={1}>Normal: level 99 takes about 64 hours</option>
                      <option value={2}>Quick (double XP)</option>
                      <option value={5}>Very quick (five times)</option>
                    </select>
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="notes">Must include or avoid</label>
                  <input id="notes" type="text" value={s.notes} maxLength={2000} onChange={(e) => set("notes", e.target.value)} placeholder="No dragons. A desert people who ride giant beetles." />
                </div>
                <div className="field">
                  <label htmlFor="seed">Map seed</label>
                  <input
                    id="seed"
                    type="number"
                    value={s.seed ?? ""}
                    onChange={(e) => set("seed", e.target.value === "" ? null : Number(e.target.value))}
                    placeholder="Random"
                  />
                  <span className="hint">The same seed and settings give the same map layout.</span>
                </div>
              </div>
            </details>
          </fieldset>

          {error && <div className="error">{error}</div>}
          {!job && (
            <div>
              <button className="btn btn-primary" type="submit" disabled={busy || s.prompt.trim().length < 3 || (!!rebuildFrom && !old)}>
                {busy ? "Starting…" : rebuildFrom ? "Rebuild world" : "Create world"}
              </button>
            </div>
          )}
        </form>

        <aside className="chronicle">
          {job ? (
            <>
              <h2>{job.status === "failed" ? "Creation stopped" : job.status === "done" ? "Your world is ready" : rebuildFrom ? "Rebuilding your world" : "Creating your world"}</h2>
              {notes.length > 0 && (
                <ul className="keep-notes">
                  {notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              )}
              <Chronicle job={job} />
              {job.status === "failed" && (
                <>
                  <div className="error">{job.error}</div>
                  <p className="muted">Finished steps are saved. Fix the problem (often LM Studio's server is off), then resume.</p>
                  <button className="btn btn-primary" onClick={resume}>
                    Resume creation
                  </button>
                </>
              )}
              {generating && <p className="muted">You can leave this page; the world keeps building and you'll find it under Your worlds.</p>}
              {generating && s.review_steps && <p className="muted">It will stop after the first step for you to review.</p>}
            </>
          ) : rebuildFrom ? (
            <>
              <h2>How a rebuild works</h2>
              <p className="muted">
                Kept parts are copied as they are, with your world editor changes. Steps you keep whole are skipped; the rest are made by the
                world-building model, which sees what you kept and fits the new parts around it.
              </p>
              <p className="muted">
                A kept town in a region that's made again moves to the new region in the same spot on the map. Kept descriptions that name
                something gone get a short touch-up.
              </p>
              <p className="muted">With review on, creation only stops at the steps that make something new.</p>
            </>
          ) : (
            <>
              <h2>What gets made</h2>
              <p className="muted">
                A history and its eras, gods, peoples and classes, regions, factions, towns, ruins and dungeons, the people who live there, an
                opening scene, a hex map, and a codex of everything.
              </p>
              <p className="muted">The world-building model runs one step at a time. Expect several minutes for a medium world.</p>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

/** Each continent's levels, as the backend shares them out (app/play/tiers.py ranges). */
export function continentLevels(continents: number, endgame: number): [number, number][] {
  const total = Math.max(1, continents);
  const end = Math.max(0, Math.min(2, endgame, total - 1));
  const normal = total - end;
  const out: [number, number][] = [];
  for (let i = 0; i < normal; i++) out.push([1 + Math.round((i * 100) / normal), Math.round(((i + 1) * 100) / normal)]);
  if (end === 1) out.push([101, 150]);
  if (end === 2) out.push([101, 125], [126, 150]);
  return out;
}
