// The world's characters: a list, the creator, and the character sheet.
import { useEffect, useState } from "react";
import { api, type Character } from "../api";
import { Markdown } from "../md";
import { AbilityBook } from "./AbilityBook";
import { Deck } from "./Deck";
import { PowerList } from "./Powers";
import { go } from "../router";
import { ABILITY_NAMES, signed } from "../rules";
import { CharacterCreator } from "./CharacterCreator";

export function Characters({ worldId, sub }: { worldId: string; sub?: string }) {
  if (sub === "new") return <CharacterCreator worldId={worldId} />;
  if (sub) return <CharacterSheet worldId={worldId} id={sub} />;
  return <CharacterList worldId={worldId} />;
}

function CharacterList({ worldId }: { worldId: string }) {
  const [list, setList] = useState<Character[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.characters(worldId).then(setList).catch((e) => setError(e.message));
  }, [worldId]);
  return (
    <div className="page">
      <div className="measure">
        <h1>Characters</h1>
        {error && <div className="error">{error}</div>}
        {list && list.length === 0 && <p className="lede">No one has set out yet. Create the hero you'll play in this world.</p>}
        <a className="btn btn-primary" href={`#/world/${worldId}/characters/new`}>
          Create a character
        </a>
        {list && list.length > 0 && (
          <ul className="atlas">
            {list.map((pc) => (
              <li key={pc.id}>
                <div>
                  <a className="world-name" href={`#/world/${worldId}/characters/${pc.id}`}>
                    {pc.name}
                  </a>
                  <span className="tagline">
                    Level {pc.level} {pc.race.name} {pc.class.name}{pc.subclass ? ` (${pc.subclass.name})` : ""}, {pc.alignment}
                    {pc.player_name && !pc.mine ? ` · played by ${pc.player_name}` : ""}
                    {pc.companion &&
                      (pc.companion.status === "active" ? " · your companion" : pc.companion.status === "candidate" ? " · might join you" : " · former companion")}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function CharacterSheet({ worldId, id }: { worldId: string; id: string }) {
  const [pc, setPc] = useState<Character | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.character(worldId, id).then(setPc).catch((e) => setError(e.message));
  }, [worldId, id]);
  if (error) return <div className="page error">{error}</div>;
  if (!pc) return <div className="page muted">Opening the character sheet…</div>;

  const remove = async () => {
    if (!window.confirm(`Delete ${pc.name}? This can't be undone.`)) return;
    await api.deleteCharacter(worldId, pc.id);
    go(`/world/${worldId}/characters`);
  };

  return (
    <div className="page">
      <article className="wide sheet">
        <header className="sheet-head">
          <div>
            <h1>{pc.name}</h1>
            <p className="lede">
              Level {pc.level} {pc.race.name} {pc.class.name}{pc.subclass ? ` (${pc.subclass.name})` : ""} · {pc.alignment}
              {pc.pronouns ? ` · ${pc.pronouns}` : ""}
            </p>
          </div>
          <div className="vitals">
            <div className="vital">
              <span className="vital-num">
                {pc.hp}
                <small>/{pc.max_hp}</small>
              </span>
              <span className="vital-label">Hit points</span>
            </div>
            <div className="vital">
              <span className="vital-num">{pc.armor_class}</span>
              <span className="vital-label">Armor class</span>
            </div>
            <div className="vital">
              <span className="vital-num">{signed(pc.initiative)}</span>
              <span className="vital-label">Initiative</span>
            </div>
            <div className="vital">
              <span className="vital-num">{pc.speed}</span>
              <span className="vital-label">Speed (ft)</span>
            </div>
          </div>
        </header>

        <div className="stat-strip">
          {Object.entries(pc.abilities).map(([a, v]) => (
            <div key={a} className="stat" title={`${ABILITY_NAMES[a]}: ${v.base} base${v.bonus ? ` ${signed(v.bonus)} from ${pc.race.name}` : ""}${v.increase ? ` ${signed(v.increase)} from leveling` : ""}`}>
              <span className="stat-label">{ABILITY_NAMES[a]}</span>
              <span className="stat-score">{v.score}</span>
              <span className="stat-mod">{signed(v.mod)}</span>
            </div>
          ))}
        </div>

        {!!pc.in_fights?.length && (
          <section className="in-fights">
            <h3>Abilities in a fight</h3>
            <table className="in-fights-table">
              <thead>
                <tr>
                  <th>Ability</th>
                  <th>Strengthens</th>
                  <th>Fight stat</th>
                  <th>Resists statuses</th>
                </tr>
              </thead>
              <tbody>
                {pc.in_fights.map((r) => (
                  <tr key={r.ability}>
                    <td>
                      {r.label} <span className="num muted">{signed(r.mod)}</span>
                    </td>
                    <td>
                      {r.cards} <span className="num">{r.card_bonus >= 0 ? `+${r.card_bonus}` : r.card_bonus}%</span>
                    </td>
                    <td>{r.stat}</td>
                    <td className="num">{r.resist}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">
              Each point of an ability makes its cards 6% stronger (a blow at least 1 more). Armor over 14 takes 1% off every blow, up to
              20%. Saving throws give a chance to shake off a foe's status; the foe's intent shows yours.
            </p>
          </section>
        )}

        <div className="sheet-cols">
          <section>
            <h3>Saving throws</h3>
            <ul className="bonus-list">
              {Object.entries(pc.saving_throws).map(([a, b]) => (
                <li key={a} data-prof={pc.save_proficiencies.includes(a) || undefined}>
                  <span>{ABILITY_NAMES[a]}</span>
                  <span className="num">{signed(b)}</span>
                </li>
              ))}
            </ul>
            <h3>Checks</h3>
            <ul className="bonus-list">
              {Object.entries(pc.skills).map(([s, b]) => (
                <li key={s} data-prof={pc.skill_proficiencies.includes(s) || undefined}>
                  <span>{s}</span>
                  <span className="num">{signed(b)}</span>
                </li>
              ))}
            </ul>
            <p className="muted small">
              Highlighted rows add your proficiency bonus ({signed(pc.proficiency_bonus)}). Passive perception {pc.passive_perception}.
            </p>
          </section>
          <section>
            <h3>Spells and abilities</h3>
            <PowerList pc={pc} />
            <details className="book-fold">
              <summary>All {pc.class.name} abilities, locked ones too</summary>
              <AbilityBook worldId={worldId} classId={pc.class.id} characterId={pc.id} onSaved={() => api.character(worldId, id).then(setPc)} />
            </details>
            <details className="book-fold">
              <summary>Card deck (for card fights, coming soon)</summary>
              <Deck worldId={worldId} characterId={pc.id} />
            </details>
            <h3>Features and traits</h3>
            {pc.features.map((f) => (
              <p key={f.name}>
                <strong>{f.name}.</strong> {f.description} <span className="muted small">({f.source})</span>
              </p>
            ))}
            <dl className="facts">
              <dt>Experience</dt>
              <dd>
                {pc.xp}
                {pc.leveling?.xp_next ? ` of ${pc.leveling.xp_next} for level ${pc.level + 1}` : " (top level for now)"}
              </dd>
              <dt>Proficiency bonus</dt>
              <dd>{signed(pc.proficiency_bonus)}</dd>
              <dt>Hit die</dt>
              <dd>d{pc.hit_die}</dd>
              <dt>Armor training</dt>
              <dd>{pc.armor_training}</dd>
              <dt>Gold</dt>
              <dd>{pc.gold}</dd>
            </dl>
            {pc.appearance && (
              <>
                <h3>Appearance</h3>
                <Markdown text={pc.appearance} />
              </>
            )}
            {pc.personality && (
              <>
                <h3>Personality</h3>
                <Markdown text={pc.personality} />
              </>
            )}
            {pc.backstory && (
              <>
                <h3>Backstory</h3>
                <Markdown text={pc.backstory} />
              </>
            )}
          </section>
        </div>
        <button className="btn btn-quiet btn-danger" onClick={remove}>
          Delete character
        </button>
      </article>
    </div>
  );
}
