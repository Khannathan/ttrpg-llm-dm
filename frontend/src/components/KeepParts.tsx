// The Rebuild page's list of what the old world is made of: keep each part, make it
// again, or pick which entries stay (app/worldgen/rebuild.py).
import type { RebuildChoice, RebuildMode, RebuildPart } from "../api";

export type Choices = Record<string, RebuildChoice>;

/** Everything kept, and every entry ticked: where a rebuild starts. */
export function keepAll(parts: RebuildPart[]): Choices {
  return Object.fromEntries(parts.map((p) => [p.key, { mode: "keep", keep: allOf(p), instructions: "" }]));
}

/** Everything made again, except the things the player made themselves. */
export function remakeAll(parts: RebuildPart[], current: Choices): Choices {
  return Object.fromEntries(
    parts.map((p) => [p.key, p.step === "" && !p.key.startsWith("continent:") ? current[p.key] : { ...current[p.key], mode: "remake", keep: [] }]),
  );
}

function allOf(p: RebuildPart): number[] {
  return (p.entries ?? []).map((_, i) => i);
}

/** Is part ``key`` kept just as it was (so the parts that need it can be kept too)? */
function whole(key: string, choices: Choices): boolean {
  return choices[key]?.mode === "keep";
}

/** Why part ``p`` can't be kept with these choices, or null. */
export function blocked(p: RebuildPart, parts: RebuildPart[], choices: Choices): string | null {
  const label = (k: string) => parts.find((x) => x.key === k)?.label ?? k;
  const missing = p.needs.filter((k) => parts.some((x) => x.key === k) && !whole(k, choices));
  if (p.key === "opening" && choices.settlements?.mode === "remake") missing.push("settlements");
  return missing.length ? `Keeping this needs ${missing.map(label).join(", ")} kept whole.` : null;
}

/** The choices as they'll be sent: a keep that can't stand becomes a remake. */
export function settled(parts: RebuildPart[], choices: Choices): Choices {
  const out: Choices = { ...choices };
  for (const p of parts) {
    if (out[p.key]?.mode === "keep" && blocked(p, parts, out)) out[p.key] = { ...out[p.key], mode: "remake" };
  }
  return out;
}

export function KeepParts({
  parts,
  choices,
  onChange,
}: {
  parts: RebuildPart[];
  choices: Choices;
  onChange: (c: Choices) => void;
}) {
  const set = (key: string, change: Partial<RebuildChoice>) => onChange({ ...choices, [key]: { ...choices[key], ...change } });
  const building = parts.filter((p) => p.step !== "");
  const yours = parts.filter((p) => p.step === "" && !p.key.startsWith("continent:"));
  const lands = parts.filter((p) => p.key.startsWith("continent:"));
  const now = settled(parts, choices);

  const row = (p: RebuildPart, own = false) => {
    const c = choices[p.key] ?? { mode: "keep", keep: allOf(p), instructions: "" };
    const why = blocked(p, parts, now);
    const shown: RebuildMode = now[p.key]?.mode ?? c.mode;
    const ticked = new Set(c.keep);
    const modes: [RebuildMode, string][] = own
      ? [
          ["keep", "Bring along"],
          ...(p.pickable ? ([["pick", "Pick"]] as [RebuildMode, string][]) : []),
          ["remake", "Leave behind"],
        ]
      : [
          ["keep", "Keep"],
          ["remake", "Make again"],
          ...(p.pickable ? ([["pick", "Pick"]] as [RebuildMode, string][]) : []),
        ];
    return (
      <li key={p.key} className="keep-part">
        <div className="keep-head">
          <strong>{p.label}</strong>
          {p.entries && <span className="muted"> · {p.entries.length}</span>}
          <div className="choices" role="radiogroup" aria-label={p.label}>
            {modes.map(([m, label]) => (
              <label className="choice" key={m}>
                <input
                  type="radio"
                  name={`keep-${p.key}`}
                  checked={shown === m}
                  disabled={m === "keep" && !!why}
                  onChange={() => set(p.key, { mode: m, keep: m === "pick" && c.keep.length === 0 ? allOf(p) : c.keep })}
                />
                <span>{label}</span>
              </label>
            ))}
          </div>
        </div>
        {why && c.mode === "keep" && <p className="hint">{why} It will be made again.</p>}
        {why && c.mode !== "keep" && <p className="hint">{why}</p>}
        {shown === "pick" && p.entries && (
          <div className="keep-pick">
            <div className="keep-pick-tools">
              <button type="button" className="link-btn" onClick={() => set(p.key, { keep: allOf(p) })}>
                Tick all
              </button>
              <button type="button" className="link-btn" onClick={() => set(p.key, { keep: [] })}>
                Untick all
              </button>
              <span className="muted">
                {ticked.size} of {p.entries.length} kept{own ? "" : "; the rest are replaced by new ones"}
              </span>
            </div>
            <ul className="keep-entries">
              {p.entries.map((e, i) => (
                <li key={i}>
                  <label className="check-row">
                    <input
                      type="checkbox"
                      checked={ticked.has(i)}
                      onChange={(ev) =>
                        set(p.key, { keep: ev.target.checked ? [...c.keep, i].sort((a, b) => a - b) : c.keep.filter((x) => x !== i) })
                      }
                    />
                    <span>
                      {e.name || <em>unnamed</em>}
                      {e.line && <span className="muted"> · {e.line}</span>}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}
        {!own && shown !== "keep" && p.step !== "" && p.key !== "map" && (
          <input
            type="text"
            className="keep-guide"
            aria-label={`Instructions for the new ${p.label.toLowerCase()}`}
            placeholder="What should the new ones be like? (optional)"
            maxLength={2000}
            value={c.instructions}
            onChange={(e) => set(p.key, { instructions: e.target.value })}
          />
        )}
      </li>
    );
  };

  return (
    <div className="keep-parts">
      <div className="keep-pick-tools">
        <button type="button" className="btn btn-quiet" onClick={() => onChange(keepAll(parts))}>
          Keep everything
        </button>
        <button type="button" className="btn btn-quiet" onClick={() => onChange(remakeAll(parts, choices))}>
          Make everything again
        </button>
      </div>
      <ul className="keep-list">{building.map((p) => row(p))}</ul>
      {lands.length > 0 && (
        <>
          <h3>Later continents</h3>
          <p className="hint">Kept whole or made again whole. Kept ones are rebuilt from their old drafts, with no waiting on the model.</p>
          <ul className="keep-list">{lands.map((p) => row(p))}</ul>
        </>
      )}
      {yours.length > 0 && (
        <>
          <h3>Things you made</h3>
          <ul className="keep-list">{yours.map((p) => row(p, true))}</ul>
        </>
      )}
    </div>
  );
}
