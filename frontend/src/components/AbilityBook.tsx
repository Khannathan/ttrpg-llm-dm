// A class's ability book: every spell and ability from level 1 to 50, locked ones too, with
// the numbers the game would use. "Review and tweak" edits the list within the balance
// curve; the server checks every change and works out the numbers again.
import { useEffect, useRef, useState } from "react";
import {
  abilityBook,
  type AbilityBook as Book,
  type BookAbility,
} from "../api";
import { ABILITY_NAMES, levelOfRank, rankOf } from "../rules";

const TIER = ["At will", "Tier 1", "Tier 2", "Tier 3", "Tier 4", "Tier 5"];
const EFFECT: Record<string, string> = {
  attack: "Spell attack",
  blast: "Blast (foes save)",
  heal: "Heal",
  shield: "Ward (temporary HP)",
  strike: "Weapon strike",
  utility: "Utility (story only)",
};

export function AbilityBook({
  worldId,
  classId,
  characterId,
  canEdit = true,
  onSaved,
}: {
  worldId: string;
  classId: string;
  characterId?: string;
  canEdit?: boolean;
  onSaved?: () => void;
}) {
  const [book, setBook] = useState<Book | null>(null);
  const [draft, setDraft] = useState<BookAbility[] | null>(null);
  const [checked, setChecked] = useState<BookAbility[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"generate" | "save" | "redraft" | null>(
    null,
  );
  const [guidance, setGuidance] = useState("");
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    setBook(null);
    setDraft(null);
    abilityBook
      .get(worldId, classId, characterId)
      .then(setBook)
      .catch((e) => setError(e.message));
  }, [worldId, classId, characterId]);

  // Check the draft a moment after each change, so the numbers and any limit show as you type.
  useEffect(() => {
    if (!draft) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      abilityBook
        .check(worldId, classId, draft)
        .then((r) => {
          setChecked(r.abilities);
          setProblem(null);
        })
        .catch((e) => {
          setChecked(null);
          setProblem(e.message);
        });
    }, 350);
    return () => window.clearTimeout(timer.current);
  }, [draft, worldId, classId]);

  const run = async (
    kind: "generate" | "save" | "redraft",
    fn: () => Promise<void>,
  ) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  if (!book)
    return <p className="muted">{error ?? "Opening the ability book…"}</p>;
  const lim = book.limits;
  const key = ABILITY_NAMES[book.class.key_ability] ?? book.class.key_ability;

  if (!book.generated) {
    return (
      <div className="book">
        <p className="muted">
          {book.class.name}'s spells and abilities haven't been written yet. The
          DM writes them the first time a hero of this class is made, or you can
          have them written now to read them first.
        </p>
        <button
          className="btn"
          disabled={!!busy}
          onClick={() =>
            run("generate", async () =>
              setBook(await abilityBook.generate(worldId, classId)),
            )
          }
        >
          {busy === "generate" ? "Writing…" : "Write them now"}
        </button>
        {busy === "generate" && (
          <p className="muted small">
            The DM model is writing. This takes about a minute.
          </p>
        )}
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  if (!draft) {
    const lvl = book.hero_level;
    const rank = book.hero_rank ?? (lvl ? rankOf(lvl) : null);
    return (
      <div className="book">
        <p className="muted small">
          Numbers shown for a hero of each ability's level with 16 {key}.
          {lvl ? ` Abilities above level ${lvl} unlock as you level up.` : ""}
        </p>
        {book.pool && (
          <p className="book-pool">
            Techniques draw on <strong>{book.pool.name}</strong>: one point per
            tier, {book.pool.by_level["1"]} points at level 1,{" "}
            {book.pool.by_level["5"]} at {levelOfRank(5)} and {book.pool.by_level["10"]} at {levelOfRank(10)}.
            A short or long rest refills it.
          </p>
        )}
        <ol className="book-list">
          {book.abilities.map((a) => (
            <BookRow
              key={a.id ?? a.name}
              a={a}
              locked={!!rank && a.level > rank}
            />
          ))}
        </ol>
        {canEdit && (
          <button
            className="btn btn-quiet"
            onClick={() => setDraft(book.abilities.map((a) => ({ ...a })))}
          >
            Review and tweak
          </button>
        )}
        <SubclassList book={book} lvl={rank} />
      </div>
    );
  }

  const put = (i: number, patch: Partial<BookAbility>) =>
    setDraft(
      draft.map((a, j) => {
        if (j !== i) return a;
        const next = { ...a, ...patch };
        const cap = lim.max_tier[String(next.level)] ?? 0;
        if (next.tier > cap) next.tier = cap;
        if (!lim.area_effects.includes(next.effect)) next.area = false;
        if (!lim.condition_effects.includes(next.effect)) next.condition = null;
        return next;
      }),
    );
  const shown = checked && checked.length === draft.length ? checked : null;

  return (
    <div className="book book-edit">
      <p className="muted small">
        Change anything below. The game sets every number from the effect and
        tier, and a tier can't go higher than this class reaches at that level.
        Changes reach every hero and companion of the class.
      </p>
      <div className="ai-ask">
        <div className="field">
          <label htmlFor="book-guide">Ask the DM for a new list</label>
          <input
            id="book-guide"
            type="text"
            maxLength={600}
            value={guidance}
            placeholder="Optional, e.g. more frost, fewer heals"
            onChange={(e) => setGuidance(e.target.value)}
          />
          <span className="hint">
            The new list replaces the one below; nothing is saved until you
            press Save.
          </span>
        </div>
        <button
          className="btn"
          disabled={!!busy}
          onClick={() =>
            run("redraft", async () =>
              setDraft(
                (await abilityBook.draft(worldId, classId, guidance)).abilities,
              ),
            )
          }
        >
          {busy === "redraft" ? "Writing…" : "Write a new list"}
        </button>
      </div>

      {draft.map((a, i) => {
        const cap = lim.max_tier[String(a.level)] ?? 0;
        return (
          <fieldset className="book-edit-row" key={i}>
            <legend className="sr-only">Ability {i + 1}</legend>
            <div className="field-row">
              <div className="field">
                <label htmlFor={`ab-name-${i}`}>Name</label>
                <input
                  id={`ab-name-${i}`}
                  type="text"
                  maxLength={60}
                  value={a.name}
                  onChange={(e) => put(i, { name: e.target.value })}
                />
              </div>
              <div className="field narrow">
                <label htmlFor={`ab-lvl-${i}`}>Level</label>
                <select
                  id={`ab-lvl-${i}`}
                  value={a.level}
                  onChange={(e) => put(i, { level: Number(e.target.value) })}
                >
                  {Array.from({ length: 10 }, (_, n) => (
                    <option key={n + 1} value={n + 1}>
                      {levelOfRank(n + 1)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor={`ab-eff-${i}`}>Effect</label>
                <select
                  id={`ab-eff-${i}`}
                  value={a.effect}
                  onChange={(e) =>
                    put(i, { effect: e.target.value as BookAbility["effect"] })
                  }
                >
                  {lim.effects.map((x) => (
                    <option key={x} value={x}>
                      {EFFECT[x] ?? x}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field narrow">
                <label htmlFor={`ab-tier-${i}`}>Power</label>
                <select
                  id={`ab-tier-${i}`}
                  value={a.tier}
                  onChange={(e) => put(i, { tier: Number(e.target.value) })}
                >
                  {Array.from({ length: cap + 1 }, (_, t) => (
                    <option key={t} value={t}>
                      {TIER[t]}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="field-row">
              {lim.area_effects.includes(a.effect) && (
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={a.area}
                    onChange={(e) => put(i, { area: e.target.checked })}
                  />
                  <span>
                    {a.effect === "blast"
                      ? "Hits up to 3 foes"
                      : "Covers the whole party"}
                  </span>
                </label>
              )}
              {lim.condition_effects.includes(a.effect) && (
                <div className="field">
                  <label htmlFor={`ab-cond-${i}`}>Leaves foes</label>
                  <select
                    id={`ab-cond-${i}`}
                    value={a.condition ?? ""}
                    onChange={(e) =>
                      put(i, { condition: e.target.value || null })
                    }
                  >
                    <option value="">No condition</option>
                    {lim.conditions.map((c) => (
                      <option
                        key={c}
                        value={c}
                        disabled={c === "stunned" && a.tier < 2}
                      >
                        {c}
                        {c === "stunned" && a.tier < 2 ? " (tier 2+)" : ""}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
            <div className="field">
              <label htmlFor={`ab-desc-${i}`}>What it looks like</label>
              <input
                id={`ab-desc-${i}`}
                type="text"
                maxLength={300}
                value={a.description}
                onChange={(e) => put(i, { description: e.target.value })}
              />
            </div>
            <p className="power-what">
              {shown
                ? shown[i]?.summary
                : problem
                  ? "Numbers update once the list is within the limits."
                  : a.summary}
            </p>
            <button
              type="button"
              className="link-btn"
              onClick={() => setDraft(draft.filter((_, j) => j !== i))}
            >
              Remove
            </button>
          </fieldset>
        );
      })}

      {draft.length < lim.max_abilities && (
        <button
          type="button"
          className="link-btn"
          onClick={() =>
            setDraft([
              ...draft,
              {
                name: "",
                level: 1,
                effect: "utility",
                tier: 0,
                area: false,
                condition: null,
                description: "",
              },
            ])
          }
        >
          Add an ability
        </button>
      )}
      <div className="book-bar">
        {problem && (
          <div className="error" role="status">
            {problem}
          </div>
        )}
        {error && <div className="error">{error}</div>}
        <div className="entry-actions">
          <button
            className="btn btn-quiet"
            onClick={() => {
              setDraft(null);
              setProblem(null);
            }}
          >
            Cancel
          </button>
          <button
            className="btn btn-primary"
            disabled={!!busy || !!problem}
            onClick={() =>
              run("save", async () => {
                await abilityBook.save(worldId, classId, draft);
                setBook(await abilityBook.get(worldId, classId, characterId));
                setDraft(null);
                onSaved?.();
              })
            }
          >
            {busy === "save" ? "Saving…" : "Save abilities"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** The class's subclasses so far: each a path chosen at level 11, with its own abilities. ``lvl`` is the hero's rank. */
function SubclassList({ book, lvl }: { book: Book; lvl: number | null }) {
  const subs = book.subclasses ?? [];
  const at = book.subclass_hero_level ?? levelOfRank(book.subclass_level ?? 3);
  return (
    <section className="book-subclasses">
      <h4>Subclasses, chosen at level {at}</h4>
      {subs.length === 0 ? (
        <p className="muted small">
          None yet. The first hero of this class to reach level {at} picks a path, and the DM writes it from their idea.
        </p>
      ) : (
        subs.map((s) => (
          <details key={s.id} className="book-fold" open={s.mine || undefined}>
            <summary>
              {s.name}
              {s.mine ? " (your path)" : ""}
            </summary>
            <p className="small">{s.description}</p>
            <ul className="small">
              {s.features.map((f) => (
                <li key={f.name}>
                  <strong>{f.name}.</strong> {f.description}
                </li>
              ))}
            </ul>
            <ol className="book-list">
              {s.abilities.map((a) => (
                <BookRow key={a.id ?? a.name} a={a} locked={!!lvl && a.level > lvl} />
              ))}
            </ol>
          </details>
        ))
      )}
    </section>
  );
}

function BookRow({ a, locked }: { a: BookAbility; locked: boolean }) {
  return (
    <li data-locked={locked || undefined}>
      <div className="power-head">
        <strong>{a.name}</strong>
        <span className="muted small">
          {locked ? `Unlocks at level ${levelOfRank(a.level)}` : `Level ${levelOfRank(a.level)}`} ·{" "}
          {a.kind === "technique" ? "Technique" : "Spell"} · {TIER[a.tier]}
        </span>
      </div>
      <p className="power-what">{a.summary}</p>
      {a.description && <p className="muted small">{a.description}</p>}
    </li>
  );
}
