import { useEffect, useState } from "react";
import { api, type PlayState } from "../api";
import { Walk } from "./Walk";
import { CardBattle } from "./CardBattle";
import type { Panel } from "./Hubs";
import "./vesper.css";

const blessings: Record<string, [string, string]> = {
  knell: ["First Knell", "Mark a foe, deal damage and draw. Sets up a Follow-up."],
  echo: ["Hollow Echo", "Strike twice. Follow-up deals 50% more against a marked foe."],
  choir: ["Choir of Ash", "Grant Ward to the whole party and draw a card."],
  toll: ["Last Toll", "Hit every enemy. Fades for this fight."],
  mercy: ["Pilgrim’s Mercy", "Heal an ally and grant Guard. Fades for this fight."],
};
const titles: Record<string, string> = {
  mine: "Dusk ore",
  forge: "The bellsmith",
  ask: "The Lantern Inn",
  hunt: "Churchyard",
  enter: "Abbey of the Silent Bell",
  crypt: "Drowned crypt",
  shrine: "Sun shrine",
  extract: "Leave the abbey",
  boss: "Abbot of the Ninth Bell",
  spoils: "Your spoils",
};
export function Vesperfall({
  world,
  state,
  run,
  busy,
  error,
  leave,
}: {
  world: string;
  state: PlayState;
  run: (title: string, fn: () => Promise<PlayState>) => Promise<boolean>;
  busy: string | null;
  error: string | null;
  leave: (p: Panel) => void;
}) {
  const hero = state.character!,
    district = state.play!.vesper,
    expedition = district?.run;
  const data = hero.vesper;
  const [panel, setPanel] = useState("");
  const [question, setQuestion] = useState("");
  const [clock, setClock] = useState(Date.now);
  const wait = Math.ceil((data?.mine_at ?? 0) - clock / 1000);
  const fighting = !!state.combat;
  const stage = expedition?.stage;
  const draft = !!expedition?.offer.length;
  const [lastStage, setLastStage] = useState(stage);
  if (stage !== lastStage) {
    setLastStage(stage);
    setPanel("");
  }
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 500);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPanel("");
    };
    window.addEventListener("keydown", key);
    return () => {
      clearInterval(timer);
      window.removeEventListener("keydown", key);
    };
  }, []);
  useEffect(() => {
    if (fighting) setPanel("");
  }, [fighting]);
  async function act(action: string, choice = "") {
    const ok = await run(action === "ask" ? "Mara is listening…" : "Resolving…", () =>
      api.vesper(world, action, choice, district?.revision ?? 0),
    );
    if (ok && action !== "mine" && action !== "share") setPanel(action === "forge" ? "spoils" : "");
  }
  const mantles = hero.inventory.filter((i) => i.bell_roll).reverse();
  const worn = hero.inventory.find((i) => i.kind === "cape" && i.equipped);
  const hunts = data?.hunts ?? 0;
  const modal = draft || panel;
  const goals =
    stage === "fork"
      ? "Choose a passage. The crypt pays more gold. The shrine restores health."
      : stage === "altar"
        ? "Challenge the abbot or bank your spoils at the exit."
        : draft
          ? "These cards last until you leave the abbey."
          : !district?.clue
            ? "Ask Mara at the Lantern Inn why the village children have gone silent."
            : !data?.hunts
              ? "Hunt the churchyard for bell fragments."
              : "Forge a mantle or venture into the Silent Abbey.";
  function button(label: string, action = panel, disabled = false) {
    return (
      <button className="vf-main" disabled={!!busy || disabled} onClick={() => act(action)}>
        {label}
      </button>
    );
  }
  const hint = expedition && !draft ? goals : "";
  return (
    <main className="vf" aria-label="Vesperfall">
      <header>
        <div>
          <strong>{hero.name}</strong> <small>LV {hero.level}</small>
          <div className="vf-health">
            <span style={{ width: (100 * hero.hp) / hero.max_hp + "%" }} />
            {hero.hp} / {hero.max_hp} HP
          </div>
        </div>
        <div className="vf-name">{expedition ? "Silent Abbey" : "Vesperfall"}</div>
        <nav>
          {!fighting && !expedition && (
            <>
              {!!state.leveling?.pending && (
                <button className="ready" onClick={() => leave("level")}>
                  Level up
                </button>
              )}
              <button onClick={() => setPanel("spoils")}>Spoils {mantles.length || ""}</button>
              <button onClick={() => leave("deck")}>Deck</button>
              <a href={"#/world/" + world + "/map"}>Map</a>
            </>
          )}
          <button onClick={() => leave("story")}>Tabletop</button>
        </nav>
      </header>
      <div className="vf-viewport">
        <Walk
          key={expedition ? "in" : "out"}
          abbey={!!expedition}
          stage={stage}
          select={setPanel}
          paused={!!modal || fighting || !!busy}
          world={world}
          players={state.players}
          allies={state.companions.length}
        />
        {fighting && (
          <div className="vf-battle">
            <CardBattle
              fight={state.combat!}
              busy={!!busy}
              onMove={(move, opts) => run("Playing…", () => api.cardMove(world, move, opts))}
              onOrder={(id, o, target) => run("Orders…", () => api.combatOrder(world, id, o, target))}
            />
          </div>
        )}
        {!fighting && modal && (
          <div className="vf-shade" onClick={() => !busy && setPanel("")}>
            <section
              role="dialog"
              aria-modal="true"
              aria-label={draft ? "Blessings" : titles[panel]}
              onClick={(e) => e.stopPropagation()}
            >
              {!draft && (
                <button className="vf-close" aria-label="Close" onClick={() => setPanel("")}>
                  ×
                </button>
              )}
              <small>
                {draft ? "PARTY DRAFT  /  ONE ACTION EACH" : expedition ? "SILENT ABBEY" : "VESPERFALL"}
              </small>
              <h2>{draft ? "Choose a blessing" : titles[panel]}</h2>
              {draft ? (
                <>
                  <p>The leader chooses one opening card for everyone. It lasts for this expedition.</p>
                  <div className="vf-draft">
                    {expedition!.offer.map((k) => (
                      <button disabled={!!busy} key={k} onClick={() => act("draft", k)}>
                        <strong>{blessings[k][0]}</strong>
                        <span>{blessings[k][1]}</span>
                      </button>
                    ))}
                  </div>
                  <button disabled={!!busy} onClick={() => act("extract")}>
                    Leave with {expedition!.gold} gold each
                  </button>
                </>
              ) : (
                <>
                  {panel === "enter" && (
                    <>
                      <p>
                        Draft two blessings, choose a wing and face the abbot. You can leave after the first fight
                        with a mantle and gold.
                      </p>
                      <p>
                        {state.play!.permadeath
                          ? "Permadeath is on. Defeat can end your story."
                          : "Defeat costs unbanked spoils and blessings. Your permanent gear and gold are safe."}
                      </p>
                      <p>
                        {district?.clue
                          ? "Missing verse · +3 Ward each fight"
                          : "Mara at the inn knows a protective verse."}
                      </p>
                      {button("Descend")}
                    </>
                  )}
                  {panel === "mine" && (
                    <>
                      <p>Dusk ore glitters in the bank. The smith needs three pieces and a bell fragment.</p>
                      <p>
                        {data?.ore ?? 0} ore · {Math.floor(hero.skill_xp?.mining ?? 0)} Mining XP
                      </p>
                      {button(wait > 0 ? "Replenishing · " + wait + "s" : "Mine the vein", "mine", wait > 0)}
                    </>
                  )}
                  {panel === "forge" && (
                    <>
                      <p>
                        Hammer silver thread into a mantle. Each stat rolls from 3 to 6. Both apply at the start of
                        every fight while equipped.
                      </p>
                      <p>
                        {data?.ore ?? 0} / 3 ore · {data?.silver ?? 0} / 1 fragment ·{" "}
                        {Math.floor(hero.skill_xp?.smithing ?? 0)} Smithing XP
                      </p>
                      {button("Forge mantle", "forge", !data?.silver || data.ore < 3)}
                    </>
                  )}
                  {panel === "hunt" && (
                    <>
                      <p>
                        {hunts % 3 === 2
                          ? "The Grave Prior is here. A mantle is guaranteed."
                          : "The Hollow Sexton patrols the tombs. Each win earns a fragment and a 25% chance of a mantle."}
                      </p>
                      <p>
                        {hunts} cleared · Guaranteed mantle in {3 - (hunts % 3)} {hunts % 3 === 2 ? "win" : "wins"}
                      </p>
                      {button("Begin hunt")}
                    </>
                  )}
                  {panel === "ask" && (
                    <>
                      {district?.clue ? (
                        <p>Mara hums the missing verse. You gain 3 Ward at the start of each abbey fight.</p>
                      ) : (
                        <>
                          <p>
                            “The children mouth the words, but only the bell makes a sound.” Mara slides a cracked
                            cup across the counter.
                          </p>
                          <textarea
                            aria-label="Investigate"
                            maxLength={600}
                            value={question}
                            placeholder="How do you investigate?"
                            onChange={(e) => setQuestion(e.target.value)}
                          />
                          <button
                            className="vf-main"
                            disabled={!!busy || !question.trim()}
                            onClick={() => act("ask", question)}
                          >
                            Ask the DM
                          </button>
                        </>
                      )}
                      {button("Recover full HP · up to 3 gold", "rest", hero.hp >= hero.max_hp)}
                    </>
                  )}
                  {panel === "crypt" && (
                    <>
                      <p>
                        The Drowned Choir guards the crypt. Defeat the elite for 30 unsecured gold and a mantle on
                        extraction.
                      </p>
                      {button("Face the choir")}
                    </>
                  )}
                  {panel === "shrine" && (
                    <>
                      <p>
                        Defeat the Ash Pilgrim to heal a third of the party’s maximum HP and secure a claim to 15
                        gold and a mantle.
                      </p>
                      {button("Enter the shrine")}
                    </>
                  )}
                  {panel === "extract" && (
                    <>
                      <p>
                        Keep {expedition?.gold} gold each{expedition?.gold ? " and a mantle" : ""}. The blessings
                        will fade.
                      </p>
                      {button("Return to town")}
                    </>
                  )}
                  {panel === "boss" && (
                    <>
                      <p>
                        Risk your spoils for 45 more gold, a mantle with rolls of 4–6 and a permanent card choice
                        for each hero.
                      </p>
                      {button("Ring the bell")}
                    </>
                  )}
                  {panel === "spoils" && (
                    <>
                      <p>
                        Equipped · {worn?.name ?? "No cape"} {worn?.bell_roll && " · " + worn.description}
                      </p>
                      {!mantles.length && (
                        <p>Hunt in the churchyard or bring the smith dusk ore and bell fragments.</p>
                      )}
                      {mantles.map((i) => (
                        <article key={i.id}>
                          <strong>{i.name}</strong> · {i.rarity} · {i.bell_roll!.origin}
                          <p>
                            Ward {i.bell_roll!.ward}/6 · Guard {i.bell_roll!.guard}/6{" "}
                            {i.bell_roll!.ward + i.bell_roll!.guard === 12 ? " · Perfect roll" : ""}
                          </p>
                          <button
                            disabled={!!busy || i.equipped}
                            onClick={() => run("Equipping…", () => api.equip(world, i.id, true))}
                          >
                            {i.equipped ? "Worn" : "Equip"}
                          </button>
                          <button disabled={!!busy} onClick={() => act("share", i.id)}>
                            Show party
                          </button>
                        </article>
                      ))}
                      <button onClick={() => leave("pack")}>Open pack</button>
                    </>
                  )}
                </>
              )}
            </section>
          </div>
        )}
      </div>
      <footer>
        <div className="vf-line">
          <strong>
            {fighting
              ? "Card battle"
              : expedition
                ? "At risk · " + expedition.gold + " gold"
                : hero.gold + " gold"}
          </strong>
          <span>
            {expedition
              ? expedition.cards.map((k) => blessings[k][0]).join(" · ")
              : (data?.ore ?? 0) +
                " ore  ·  " +
                (data?.silver ?? 0) +
                " fragments  ·  " +
                (data?.clears ?? 0) +
                " clears"}
          </span>
          {!expedition &&
            !fighting &&
            !modal &&
            district?.notice?.startsWith("Churchyard cleared") &&
            button("Hunt again", "hunt")}
          <span>{fighting ? "Play cards, then end your turn" : "WASD · E to interact · Click to walk"}</span>
        </div>
        {hint && !fighting && <div>{hint}</div>}
        <div aria-live="polite" className={error ? "vf-error" : ""}>
          {error || busy || (fighting ? state.messages.at(-1)?.text : district?.notice) || goals}
        </div>
      </footer>
    </main>
  );
}
