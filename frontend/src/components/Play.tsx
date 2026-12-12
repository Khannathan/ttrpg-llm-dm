// The game itself: the story log, what you say to the DM, rolls, fights and rest.
import { useEffect, useRef, useState } from "react";
import { api, listen, type PlayMessage, type PlayState, type Quest } from "../api";
import { Paragraphs } from "../md";
import { Benched, CompanionCard, Recruit } from "./Companion";
import { Pack, ShopView } from "./Gear";
import { LevelUpView } from "./LevelUp";
import { SubclassView } from "./Subclass";
import { AbilitiesView } from "./Powers";
import { QuestLog } from "./Quests";
import { StandingView } from "./Standing";
import { SkillsPanel } from "./Skills";
import { AwayReport, DelveBar, GrindBar, GrindPanel } from "./Grind";
import { RelicsPanel } from "./Relics";
import { PetsPanel } from "./Pets";
import { RenownPanel } from "./Renown";
import { ManpowerPanel } from "./Manpower";
import { BuildingPanel } from "./Building";
import { GuildPanel } from "./Guild";
import { ShipsPanel } from "./Ships";
import { ArtifactsPanel } from "./Artifacts";
import { MountsPanel } from "./Mounts";
import { NewsView } from "./News";
import { CardBattle } from "./CardBattle";
import { DeckBuilder } from "./DeckBuilder";
import { useMe } from "../account";
import { GatheringBar, PartyPanel, usePartyRoster } from "./Party";
import { TradeWindow, useTrade } from "./Trade";
import { worse } from "./playUtil";
import { StoryLog, StoryOver, recapText } from "./StoryLog";
import { Begin, modeLine } from "./Begin";
import { CharacterPanel, Composer, LootShares, RoadBar } from "./PlaySide";


export function Play({ worldId }: { worldId: string }) {
  const [state, setState] = useState<PlayState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // what we're waiting on
  const [pendingText, setPendingText] = useState<string | null>(null);
  const [beginAgain, setBeginAgain] = useState(false);
  const [choosing, setChoosing] = useState(false); // picking which of your heroes to play
  const [panel, setPanel] = useState<"story" | "pack" | "shop" | "recruit" | "standing" | "level" | "abilities" | "quests" | "news" | "subclass" | "skills" | "deck" | "grind" | "relics" | "pets" | "mounts" | "renown" | "manpower" | "building" | "guild" | "ships" | "artifacts">("story");
  const [notice, setNotice] = useState<string | null>(null);
  const [live, setLive] = useState<string>(""); // the DM's narration as it's written
  const [settled, setSettled] = useState<PlayMessage[]>([]); // rolls and blows already decided
  const [warming, setWarming] = useState<string | null>(null);
  const [recap, setRecap] = useState(true); // shown when you come back, until you act
  const [freshAfter, setFreshAfter] = useState<number>(Infinity); // messages newer than this animate
  const myId = useMe()?.account?.id;
  // Another player's turn with the DM: who, and the narration as it arrives.
  const [others, setOthers] = useState<{ who: string; text: string; waiting: number } | null>(null);
  const [gathering, setGathering] = useState<PlayState["gathering"]>(null);
  const roster = usePartyRoster(worldId, state?.adventure ?? null);
  const trading = useTrade(worldId, state?.character?.id ?? null);
  useEffect(() => setGathering(roster.roster?.gathering ?? null), [roster.roster]);
  const busyRef = useRef<string | null>(null);
  busyRef.current = busy;

  useEffect(() => {
    api
      .play(worldId)
      .then((s) => {
        setState(s);
        setFreshAfter(s.messages.length ? s.messages[s.messages.length - 1].id : 0);
      })
      .catch((e) => setError(e.message));
    // Load the DM model now, so the first turn doesn't wait for it. Only say so if it's slow.
    let done = false;
    const slow = window.setTimeout(() => !done && setWarming("Loading the DM model in LM Studio…"), 700);
    api
      .warm("dm")
      .then((r) => setWarming(r.status === "error" ? `The DM model didn't load: ${r.error}` : null))
      .catch(() => setWarming(null))
      .finally(() => {
        done = true;
        window.clearTimeout(slow);
      });
    return () => window.clearTimeout(slow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);

  // Other players share the DM. While it answers one of them, say so (their story stays
  // theirs: only show the words if it's this hero's own adventure), and reload when
  // someone changes this adventure or the heroes in it.
  const heroRef = useRef<string | null>(null);
  heroRef.current = state?.adventure ?? state?.character?.id ?? null;
  const fightingRef = useRef(false); // a picture finished drawing: worth a reload mid-fight
  fightingRef.current = !!state?.combat;
  useEffect(() => {
    return listen(worldId, (e) => {
      const mine = busyRef.current !== null;
      const same = !!e.hero && e.hero === heroRef.current;
      if (e.kind === "busy" && !mine) setOthers({ who: e.who ?? "Someone", text: "", waiting: e.waiting ?? 0 });
      else if (e.kind === "live" && !mine)
        setOthers((o) => ({ who: e.who ?? o?.who ?? "Someone", text: same ? e.text ?? "" : "", waiting: o?.waiting ?? 0 }));
      else if (e.kind === "idle") setOthers(null);
      else if (e.kind === "kicked" && e.account === myId) window.location.reload();
      else if (e.kind === "rewound" && e.by !== myId) {
        setNotice(`The host turned the world back ${e.minutes ?? "a few"} minutes.`);
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
      }
      else if (e.kind === "gather" && same) setGathering(e.gathering ?? null);
      else if (e.kind === "clock" && e.clock) {
        const c = e.clock;
        // A new day can bring news and a fresh long rest: reload; otherwise just move the hands.
        if (e.new_day && !mine)
          api
            .play(worldId)
            .then(setState)
            .catch(() => {});
        else setState((s) => (s ? { ...s, clock: c } : s));
      }
      else if (e.kind === "art" && !mine && fightingRef.current)
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
      else if (e.kind === "changed" && e.by !== myId && !mine && (same || e.area === "characters"))
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
    });
  }, [worldId, myId]);

  // Coming back to the story from another panel shouldn't replay old dice.
  useEffect(() => {
    if (panel !== "story" && state?.messages.length) setFreshAfter(state.messages[state.messages.length - 1].id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [panel]);

  // While the DM writes, show the narration as it arrives.
  useEffect(() => {
    if (!busy) {
      setLive("");
      setSettled([]);
      return;
    }
    let stop = false;
    const last = state?.messages.length ? state.messages[state.messages.length - 1].id : 0;
    const tick = async () => {
      while (!stop) {
        try {
          const r = await api.live(worldId, last);
          if (!stop) {
            const done = r.messages.filter((m) => m.kind !== "player");
            setSettled(done);
            // Once the narration is saved as a message, stop showing the draft of it.
            setLive(done.some((m) => m.kind === "dm") ? "" : r.text);
          }
        } catch {
          /* the next tick will try again */
        }
        await new Promise((ok) => window.setTimeout(ok, 300));
      }
    };
    tick();
    return () => {
      stop = true;
    };
  }, [busy, worldId]);

  const run = async (label: string, fn: () => Promise<PlayState>, said?: string) => {
    setBusy(label);
    setError(null);
    setPendingText(said ?? null);
    setNotice(null);
    setRecap(false);
    try {
      const next = await fn();
      setState(next);
      if ("gathering" in next) setGathering(next.gathering ?? null);
      else setGathering(null);
        roster.refresh();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(null);
      setPendingText(null);
    }
  };

  const questAct = (q: Quest, action: "accept" | "decline" | "abandon") =>
    run(action === "accept" ? "Taking it on…" : action === "decline" ? "Declining…" : "Abandoning…", () => api.questAction(worldId, q.id, action));

  if (!state) return error ? <div className="page error">{error}</div> : <div className="page muted">Opening the adventure…</div>;
  if (!state.active || !state.play || !state.character || beginAgain || choosing) {
    return (
      <Begin
        worldId={worldId}
        currentId={state.active ? state.character?.id ?? null : null}
        restart={beginAgain}
        busy={!!busy}
        onCancel={state.active && state.play && state.character ? () => (setBeginAgain(false), setChoosing(false)) : undefined}
        onStart={async (id, difficulty, permadeath, restart) => {
          if (await run("Setting the scene…", () => api.startPlay(worldId, id, restart, difficulty, permadeath))) {
            setBeginAgain(false);
            setChoosing(false);
          }
        }}
        onContinue={async (id) => {
          if (await run("Picking up the story…", () => api.switchHero(worldId, id))) {
            setBeginAgain(false);
            setChoosing(false);
          }
        }}
        error={error}
      />
    );
  }
  const over = !!state.play.over;
  const party = [state.character, ...state.companions];
  const worn = party.some((c) => worse(c));
  const shortLeft = state.short_rests_left ?? 2;
  const shortRestWhy = !shortLeft
    ? { ok: false, text: "Two short rests a day; more when a new day comes (every real hour)" }
    : !party.some((c) => worse(c, true))
      ? { ok: false, text: "Nobody needs a breather" }
      : { ok: true, text: `An hour's breather: heal a little and refill Focus (${shortLeft} left today)` };
  const quests = state.quests ?? [];
  const underWay = quests.filter((q) => q.status === "active").length;
  const offerWaiting = quests.some((q) => q.status === "offered");

  return (
    <div className="play-layout">
      <section className="play-main" aria-label={{ story: "Story", pack: "Pack", shop: "Shop", recruit: "Find a companion", standing: "Standing", level: "Level up", abilities: "Spells and abilities", quests: "Quests", news: "News", subclass: "Subclass", skills: "Skills", deck: "Your deck", grind: "Grind spots", relics: "Relics", pets: "Pets", mounts: "Mounts", renown: "Renown", manpower: "Manpower", building: "Building", guild: "Guild", ships: "Ships", artifacts: "Artifacts of Power" }[panel]}>
        {trading.trade && (
          <TradeWindow
            worldId={worldId}
            trade={trading.trade}
            inventory={state.character.inventory ?? []}
            gold={state.character.gold ?? 0}
            onTrade={trading.setTrade}
            onDone={() =>
              api
                .play(worldId)
                .then(setState)
                .catch(() => {})
            }
          />
        )}
        {panel === "abilities" && (
          <div className="story-log">
            <AbilitiesView worldId={worldId} state={state} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "level" && (
          <div className="story-log">
            <LevelUpView worldId={worldId} pc={state.character} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "subclass" && (
          <div className="story-log">
            <SubclassView worldId={worldId} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "pack" && (
          <div className="story-log">
            <Pack
              worldId={worldId}
              pc={state.character}
              inCombat={state.play.mode === "combat"}
              onState={setState}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "shop" && (
          <div className="story-log">
            <ShopView worldId={worldId} pc={state.character} onState={setState} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "quests" && (
          <div className="story-log">
            <QuestLog
              worldId={worldId}
              quests={state.quests ?? []}
              busy={!!busy}
              onAct={questAct}
              onPin={(q, placeId) => run("Moving the marker…", () => api.questMarker(worldId, q.id, placeId))}
              onTakeJob={(j) => run("Taking the job…", () => api.takeJob(worldId, j.id))}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "deck" && (
          <div className="story-log">
            <DeckBuilder worldId={worldId} onClose={() => setPanel("story")} onChanged={() => api.play(worldId).then(setState).catch(() => undefined)} />
          </div>
        )}
        {panel === "grind" && (
          <div className="story-log">
            <GrindPanel
              worldId={worldId}
              busy={busy}
              inFight={!!state.combat}
              onRun={run}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "mounts" && (
          <div className="story-log">
            <MountsPanel worldId={worldId} busy={busy} inFight={!!state.combat} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "artifacts" && (
          <div className="story-log">
            <ArtifactsPanel worldId={worldId} busy={busy} inFight={!!state.combat} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "ships" && (
          <div className="story-log">
            <ShipsPanel worldId={worldId} busy={busy} inFight={!!state.combat} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "guild" && (
          <div className="story-log">
            <GuildPanel worldId={worldId} busy={busy} inFight={!!state.combat} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "building" && (
          <div className="story-log">
            <BuildingPanel worldId={worldId} busy={busy} inFight={!!state.combat} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "manpower" && (
          <div className="story-log">
            <ManpowerPanel worldId={worldId} busy={busy} inFight={!!state.combat} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "renown" && (
          <div className="story-log">
            <RenownPanel worldId={worldId} busy={busy} inFight={!!state.combat} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "pets" && (
          <div className="story-log">
            <PetsPanel worldId={worldId} busy={busy} inFight={!!state.combat} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "relics" && (
          <div className="story-log">
            <RelicsPanel worldId={worldId} busy={busy} inFight={!!state.combat} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "skills" && (
          <div className="story-log">
            <SkillsPanel worldId={worldId} heroId={state.character.id} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "standing" && (
          <div className="story-log">
            <StandingView
              worldId={worldId}
              gold={state.character?.gold ?? 0}
              onState={setState}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "news" && (
          <div className="story-log">
            {error && <div className="error">{error}</div>}
            <NewsView
              worldId={worldId}
              inTown={!!state.character.location?.settlement_id && !state.combat && !over}
              busy={!!busy}
              refresh={state.clock.day}
              onPassTime={(days) => run("Passing time…", () => api.passTime(worldId, days))}
              onDefend={() => run("The raiders come…", () => api.raidDefend(worldId)).then((ok) => ok && setPanel("story"))}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "recruit" && (
          <div className="story-log">
            <Recruit worldId={worldId} state={state} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "story" && (
          <>
            <StoryLog
              messages={busy ? [...state.messages, ...settled.filter((m) => m.id > (state.messages.at(-1)?.id ?? 0))] : state.messages}
              character={state.character}
              pendingText={pendingText}
              busy={busy}
              notice={notice ?? warming}
              live={live}
              freshAfter={freshAfter}
              recap={recap && state.messages.length > 1 ? recapText(state) : null}
              quests={quests}
              onQuest={busy || over ? undefined : questAct}
              day={state.clock.day}
            />
            {others && !busy && (
              <div className="notice others-turn" aria-live="polite">
                <strong>The DM is answering {others.who}…</strong>
                {!others.text && <span className="muted"> Anything you do now waits its turn.</span>}
                {others.text && <Paragraphs text={others.text} />}
                {others.waiting > 0 && <span className="muted"> {others.waiting} more waiting.</span>}
              </div>
            )}
            {state.journey && (
              <RoadBar
                key={`${state.journey.dest.join(",")}:${state.play.turn}`}
                journey={state.journey}
                busy={!!busy}
                onArrive={() => run("Arriving…", () => api.arrive(worldId))}
              />
            )}
            {gathering && !busy && (
              <GatheringBar
                g={gathering}
                me={state.character.id}
                onNow={() => run("The DM is writing…", () => api.actNow(worldId))}
                onTakeBack={() => run("Taking it back…", () => api.takeBack(worldId))}
              />
            )}
            {!over && state.combat && (
              <CardBattle
                fight={state.combat}
                busy={!!busy}
                onMove={(move, opts) => run(move === "end" ? "The foes move…" : "Playing…", () => api.cardMove(worldId, move, opts))}
                onOrder={(ally, order, target) => run("Giving orders…", () => api.combatOrder(worldId, ally, order, target))}
                onBoard={(target) => run("Boarding…", () => api.navalBoard(worldId, target))}
              />
            )}
            {state.play?.away?.status === "done" && (
              <AwayReport run={state.play.away} busy={busy} onSeen={() => run("…", () => api.awaySeen(worldId))} />
            )}
            {state.play?.away?.status === "active" && (
              <p className="notice">
                {state.play.away.began
                  ? `The party is grinding at ${state.play.away.name}.`
                  : `The party will grind at ${state.play.away.name} once you've gone.`}{" "}
                <button className="btn btn-small" disabled={!!busy} onClick={() => run("Calling the party back…", () => api.awayStop(worldId))}>
                  Call them back
                </button>
              </p>
            )}
            {!over && !state.combat && state.play?.delve && !state.play.challenge && (
              <DelveBar worldId={worldId} delve={state.play.delve} busy={busy} onRun={run} />
            )}
            {!over && !state.combat && state.play?.grind && !state.play?.delve && (
              <GrindBar worldId={worldId} grind={state.play.grind} busy={busy} onRun={run} onOpen={() => setPanel("grind")} />
            )}
            {over ? (
              <StoryOver name={state.character.name} onBegin={() => setChoosing(true)} />
            ) : (
              <Composer
                state={state}
                busy={busy}
                error={error}
                onSay={(text) => run("The DM is writing…", () => api.act(worldId, text), text)}
                onChat={
                  state.players?.length
                    ? async (text) => {
                        try {
                          const { message } = await api.chat(worldId, text);
                          setState((s) => (s ? { ...s, messages: [...s.messages, message] } : s));
                          return true;
                        } catch (e) {
                          setError((e as Error).message);
                          return false;
                        }
                      }
                    : undefined
                }
                onRoll={() => run("Drawing your cards…", () => api.rollCheck(worldId))}
                onChallenge={(cards) => run("Playing your cards…", () => api.playChallenge(worldId, cards))}
              />
            )}
          </>
        )}
      </section>
      <aside className="sidebar play-side">
        <CharacterPanel
          worldId={worldId}
          pc={state.character}
          day={state.clock.day}
          clock={state.clock}
          leveling={state.leveling}
          titles={state.titles ?? []}
          wanted={state.wanted ?? []}
          upkeep={state.upkeep ?? null}
        />
        <p className="muted small play-mode">{modeLine(state.play.difficulty, state.play.permadeath)}</p>
        <LootShares state={state} worldId={worldId} onState={setState} />
        <PartyPanel
          worldId={worldId}
          roster={roster.roster}
          busy={!!busy || !!state.combat}
          onState={(s) => {
            setState(s);
            setGathering(null);
            roster.refresh();
          }}
          onRoster={roster.set}
          onError={setError}
          onTrade={(heroId) =>
            api
              .tradeWith(worldId, heroId)
              .then((r) => trading.setTrade(r.trade))
              .catch((e) => setError(e.message))
          }
        />
        {!!state.leveling?.pending && !state.combat && !over && (
          <button
            className="btn btn-primary level-cta"
            aria-pressed={panel === "level"}
            onClick={() => setPanel(panel === "level" ? "story" : "level")}
          >
            Level up to {state.leveling.level + 1}
          </button>
        )}
        {!!state.leveling?.subclass_due && !state.leveling.pending && !state.combat && !over && (
          <button
            className="btn btn-primary level-cta"
            aria-pressed={panel === "subclass"}
            onClick={() => setPanel(panel === "subclass" ? "story" : "subclass")}
          >
            Choose your subclass
          </button>
        )}
        <div className="side-actions">
          {!!state.character.powers?.length && !state.combat && !over && (
            <button className="btn" aria-pressed={panel === "abilities"} onClick={() => setPanel(panel === "abilities" ? "story" : "abilities")}>
              Spells and abilities
            </button>
          )}
          <button className="btn" aria-pressed={panel === "pack"} onClick={() => setPanel(panel === "pack" ? "story" : "pack")}>
            Your pack ({(state.character.inventory ?? []).length})
          </button>
          <button className="btn" aria-pressed={panel === "skills"} onClick={() => setPanel(panel === "skills" ? "story" : "skills")}>
            Skills
          </button>
          {!state.combat && !over && (
            <button className="btn" aria-pressed={panel === "deck"} onClick={() => setPanel(panel === "deck" ? "story" : "deck")}>
              Your deck
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "grind"} onClick={() => setPanel(panel === "grind" ? "story" : "grind")}>
              Grind spots
            </button>
          )}
          {!over && state.addons?.includes("artifacts_of_power") && (
            <button className="btn" aria-pressed={panel === "artifacts"} onClick={() => setPanel(panel === "artifacts" ? "story" : "artifacts")}>
              Artifacts
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "ships"} onClick={() => setPanel(panel === "ships" ? "story" : "ships")}>
              Ships
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "mounts"} onClick={() => setPanel(panel === "mounts" ? "story" : "mounts")}>
              Mounts
            </button>
          )}
          {!over && state.addons?.includes("building") && (
            <button className="btn" aria-pressed={panel === "guild"} onClick={() => setPanel(panel === "guild" ? "story" : "guild")}>
              Guild
            </button>
          )}
          {!over && state.addons?.includes("building") && (
            <button className="btn" aria-pressed={panel === "building"} onClick={() => setPanel(panel === "building" ? "story" : "building")}>
              Building
            </button>
          )}
          {!over && state.addons?.includes("manpower") && (
            <button className="btn" aria-pressed={panel === "manpower"} onClick={() => setPanel(panel === "manpower" ? "story" : "manpower")}>
              Manpower
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "renown"} onClick={() => setPanel(panel === "renown" ? "story" : "renown")}>
              Renown
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "pets"} onClick={() => setPanel(panel === "pets" ? "story" : "pets")}>
              Pets
            </button>
          )}
          {!over && (
            <button className="btn" aria-pressed={panel === "relics"} onClick={() => setPanel(panel === "relics" ? "story" : "relics")}>
              Relics
            </button>
          )}
          {(quests.length > 0 || !over) && (
            <button
              className={`btn${offerWaiting ? " btn-attention" : ""}`}
              aria-pressed={panel === "quests"}
              onClick={() => setPanel(panel === "quests" ? "story" : "quests")}
            >
              {`Quests${underWay ? ` (${underWay} under way)` : ""}${offerWaiting ? ", an offer waits" : ""}`}
            </button>
          )}
          <button className="btn" aria-pressed={panel === "standing"} onClick={() => setPanel(panel === "standing" ? "story" : "standing")}>
            Your standing
          </button>
          <button className="btn" disabled={!!busy || state.play.mode === "combat"} onClick={() => setChoosing(true)}>
            Play another hero
          </button>
          <button className="btn" aria-pressed={panel === "news"} onClick={() => setPanel(panel === "news" ? "story" : "news")}>
            {state.character.location?.settlement_id ? "News and pass time" : "News of the world"}
          </button>
          {state.character.location?.settlement_id && !state.combat && !over && (
            <button className="btn" aria-pressed={panel === "shop"} onClick={() => setPanel(panel === "shop" ? "story" : "shop")}>
              Visit the shop
            </button>
          )}
          {state.character.location?.settlement_id && !state.combat && !over && (roster.roster?.room ?? 4 - state.companions.length - 1) > 0 && (
            <button className="btn" aria-pressed={panel === "recruit"} onClick={() => setPanel(panel === "recruit" ? "story" : "recruit")}>
              {state.candidate ? `Talk to ${state.candidate.name}` : "Look for a companion"}
            </button>
          )}
        </div>
        {over ? null : state.combat ? (
          <p className="muted small">A card fight is on: your hand is under the story.</p>
        ) : (
          <div className="side-actions">
            <a className="btn" href={`#/world/${worldId}/map`}>
              Travel on the map
            </a>
            <button
              className="btn"
              disabled={!!busy || !shortRestWhy.ok}
              onClick={() => run("Resting…", () => api.shortRest(worldId))}
              title={shortRestWhy.text}
            >
              Take a short rest
            </button>
            <button
              className="btn"
              disabled={!!busy || !worn || state.long_rest_ready === false}
              onClick={() => run("Resting…", () => api.rest(worldId))}
              title={
                state.long_rest_ready === false
                  ? "You can make camp once a day. A new day comes every hour of real time."
                  : worn
                    ? "Make camp and sleep: full HP, spells and pools (once a day)"
                    : "You're already rested"
              }
            >
              Make camp
            </button>
          </div>
        )}
        {state.companions.map((c) => (
          <CompanionCard
            key={c.id}
            worldId={worldId}
            c={c}
            others={state.companions.filter((o) => o.id !== c.id)}
            canPart={!state.combat && !busy}
            onState={setState}
          />
        ))}
        <Benched worldId={worldId} list={state.benched ?? []} disabled={!!state.combat || !!busy} onState={setState} />
      </aside>
    </div>
  );
}

// ---- before the adventure -----------------------------------------------------

// ---- the story log ---------------------------------------------------------------

// ---- what the player says ------------------------------------------------------

// ---- sidebar -----------------------------------------------------------------------

