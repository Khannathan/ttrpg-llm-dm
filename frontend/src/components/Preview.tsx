import { useEffect, useState } from "react";
import { api } from "../api";
import { go } from "../router";

export function Preview() {
  const [demo, setDemo] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api
      .settings()
      .then((s) => setDemo(s.llm.fake))
      .catch(() => {});
  }, []);
  if (!demo) return null;
  async function create() {
    setCreating(true);
    try {
      const { world_id: w } = await api.createWorld({
        prompt: "Vesperfall, a medieval mining town under a silent abbey.",
        genre: "Medieval high fantasy",
        tone: "Gothic",
        magic_level: "high",
        tech_level: "medieval",
        world_size: "small",
        race_count: null,
        faction_count: null,
        npcs_per_settlement: null,
        content_rating: "teen",
        ruleset: "5e_like",
        notes: "",
        seed: 3,
      });
      for (let i = 0; i < 180; i++) {
        const info = await api.world(w);
        if (info.status === "failed") throw Error(info.error || "World creation failed.");
        if (info.status === "ready") {
          const o = await api.characterOptions(w);
          const hero = await api.createCharacter(w, {
            name: "Aveline",
            pronouns: "she/her",
            race_id: o.races[0].id,
            class_id: o.classes[0].id,
            alignment: "neutral good",
            method: "standard_array",
            base_scores: Object.fromEntries(o.abilities.map((a, i) => [a, o.standard_array[i]])),
            skills: ["Perception", "Stealth", "Sleight of Hand"],
            appearance: "Ivory plate and a crimson cloak.",
            personality: "Inquisitive",
            backstory: "A returning pilgrim.",
            roll_id: null,
          });
          await api.startPlay(w, hero.id, false, "normal", false);
          go("/world/" + w + "/play");
          return;
        }
        await new Promise((r) => setTimeout(r, 500));
      }
      go("/world/" + w);
    } catch (e) {
      setError((e as Error).message);
      setCreating(false);
    }
  }
  return (
    <section className="vf-preview">
      <small>OFFLINE PLAYTEST</small>
      <h2>Vesperfall</h2>
      <p>Begin as Aveline at the foot of the Silent Abbey. The demo uses a stand-in DM and a fresh world.</p>
      <button disabled={creating} className="btn btn-primary" onClick={create}>
        {creating ? "Preparing the town…" : "Play Vesperfall"}
      </button>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
