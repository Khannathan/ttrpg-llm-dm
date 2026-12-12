// Beginning an adventure: pick a hero, a difficulty and permadeath.
import { useEffect, useState } from "react";
import { api, type Character, type Difficulty } from "../api";

export const DIFFICULTIES: { key: Difficulty; name: string; text: string }[] = [
  { key: "story", name: "Story", text: "Smaller fights. For when you're here for the tale." },
  { key: "normal", name: "Normal", text: "Fights a lone hero usually wins, and bosses that can kill." },
  { key: "hard", name: "Hard", text: "More foes and tougher ones. Plan, retreat, rest." },
];

export function modeLine(difficulty: Difficulty | undefined, permadeath: boolean | undefined) {
  const name = DIFFICULTIES.find((d) => d.key === (difficulty ?? "normal"))?.name ?? "Normal";
  return `${name} difficulty${permadeath ? ", one life" : ""}`;
}

export function Begin({
  worldId,
  currentId,
  restart,
  busy,
  onStart,
  onContinue,
  onCancel,
  error,
}: {
  worldId: string;
  currentId: string | null;
  restart: boolean;
  busy: boolean;
  onStart: (id: string, difficulty: Difficulty, permadeath: boolean, restart: boolean) => void;
  onContinue: (id: string) => void;
  onCancel?: () => void;
  error: string | null;
}) {
  const [list, setList] = useState<Character[] | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [difficulty, setDifficulty] = useState<Difficulty>("normal");
  const [permadeath, setPermadeath] = useState(false);
  useEffect(() => {
    api.characters(worldId).then((cs) => {
      // Your own heroes; each has their own story in this shared world.
      const mine = cs.filter((c) => c.owner === "player" && c.mine !== false);
      setList(mine);
      const living = mine.filter((c) => !c.dead);
      const current = living.find((c) => c.id === currentId);
      if (restart && current) setPick(current.id);
      else if (living.length) setPick((living.find((c) => c.id !== currentId) ?? living[living.length - 1]).id);
    });
  }, [worldId, currentId, restart]);

  if (!list) return <div className="page muted">Gathering your heroes…</div>;
  const living = list.filter((c) => !c.dead);
  const chosen = list.find((c) => c.id === pick) ?? null;
  const underWay = !!chosen?.adventure && !chosen.adventure.over;
  const startingOver = restart && chosen?.id === currentId;
  const carryOn = underWay && !startingOver;
  return (
    <div className="page">
      <div className="measure">
        <h1>{startingOver ? "Begin a new story" : "Who sets out?"}</h1>
        {living.length === 0 ? (
          <>
            <p className="lede">{list.length ? "Every hero of yours in this world has fallen. Make a new one." : "You'll need a hero first."}</p>
            <p className="begin-row">
              <a className="btn btn-primary" href={`#/world/${worldId}/characters/new`}>
                Create a character
              </a>
              {onCancel && (
                <button className="btn" onClick={onCancel}>
                  Back to the story
                </button>
              )}
            </p>
          </>
        ) : (
          <>
            <p className="lede">
              {startingOver
                ? "This starts your hero over from the world's opening scene. The world itself, and everyone else's stories, carry on."
                : "Pick your hero. Each of your heroes has their own story here, and picks up where they left off."}
            </p>
            <div className="pick-list" role="radiogroup" aria-label="Character">
              {list.map((c) => (
                <label key={c.id} className="pick" data-selected={pick === c.id || undefined} data-dead={c.dead || undefined}>
                  <input type="radio" name="hero" checked={pick === c.id} disabled={c.dead} onChange={() => setPick(c.id)} />
                  <span className="pick-name">{c.name}</span>
                  <span className="pick-facts">
                    {c.dead ? "Fallen" : `Level ${c.level} ${c.race.name} ${c.class.name}${c.subclass ? ` (${c.subclass.name})` : ""}`}
                    {!c.dead && (c.id === currentId ? " · playing now" : c.adventure && !c.adventure.over ? " · story under way" : " · not set out yet")}
                  </span>
                </label>
              ))}
            </div>
            {!carryOn && (
              <fieldset className="begin-settings">
                <legend>How hard should fights be?</legend>
                <div className="pick-list" role="radiogroup" aria-label="Difficulty">
                  {DIFFICULTIES.map((d) => (
                    <label key={d.key} className="pick" data-selected={difficulty === d.key || undefined}>
                      <input type="radio" name="difficulty" checked={difficulty === d.key} onChange={() => setDifficulty(d.key)} />
                      <span className="pick-name">{d.name}</span>
                      <span className="pick-facts">{d.text}</span>
                    </label>
                  ))}
                </div>
                <label className="check-row">
                  <input type="checkbox" checked={permadeath} onChange={(e) => setPermadeath(e.target.checked)} />
                  <span>
                    <strong>One life.</strong> If your hero falls in battle, they die and this story ends. Without it, a lost fight leaves
                    you beaten, robbed and alive.
                  </span>
                </label>
              </fieldset>
            )}
            {error && <div className="error">{error}</div>}
            <p className="begin-row">
              {carryOn ? (
                <button className="btn btn-primary" disabled={!chosen || busy} onClick={() => chosen && onContinue(chosen.id)}>
                  {`Continue ${chosen?.name}'s story`}
                </button>
              ) : (
                <button
                  className="btn btn-primary"
                  disabled={!chosen || busy}
                  onClick={() => chosen && onStart(chosen.id, difficulty, permadeath, !!chosen.adventure)}
                >
                  {startingOver ? "Start over" : "Begin the adventure"}
                </button>
              )}
              {onCancel && (
                <button className="btn" onClick={onCancel}>
                  Back to the story
                </button>
              )}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
