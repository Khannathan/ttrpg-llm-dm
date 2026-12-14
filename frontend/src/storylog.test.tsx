import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { PlayMessage } from "./api";
import { Message } from "./components/StoryLog";

const base = { name: "Aelot", first: false, fresh: false, quests: [] };

describe("Story log roll lines", () => {
  it("draws a finished deck skill check, which has no d20 roll", () => {
    // Shape of a real message from a save that went blank (rework stage 12+ challenges).
    const m = {
      id: 16,
      turn: 7,
      kind: "roll",
      text: "Insight challenge ...",
      data: {
        challenge: { label: "Insight", dc: 12, reason: "to read the room", mode: "disadvantage", target: 10, score: 12, round: 2, stake: { text: "3 gold" }, log: [] },
        check: { skill: "insight", label: "Insight", dc: 12 },
        success: true,
      },
    } as unknown as PlayMessage;
    const html = renderToStaticMarkup(<Message m={m} {...base} />);
    expect(html).toContain("Insight challenge with disadvantage to read the room");
    expect(html).toContain("<strong>12</strong> points, 10 needed, in 2 rounds");
    expect(html).toContain("Success");
  });

  it("still draws an ordinary d20 roll", () => {
    const m = {
      id: 3,
      turn: 2,
      kind: "roll",
      text: "Persuasion ...",
      data: {
        roll: { rolls: [14], kept: [14], modifier: 3, total: 17 },
        check: { label: "Persuasion", dc: 13, reason: "haggle", mode: "normal" },
        success: true,
        natural: 14,
      },
    } as unknown as PlayMessage;
    const html = renderToStaticMarkup(<Message m={m} {...base} />);
    expect(html).toContain("Persuasion check to haggle");
    expect(html).toContain("<strong>17</strong> against DC");
  });
});
