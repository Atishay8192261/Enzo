import { describe, expect, it } from "vitest";
import { initialState } from "./chat.ts";
import { FACE, mood, moodWords } from "./persona.ts";

const ready = { ...initialState, status: "ready" as const, online: true };
const card = {
  id: "a1",
  tool: "send_email",
  arguments: {},
} as unknown as (typeof initialState.approvals)[number];

describe("mood (ADR 0081)", () => {
  it("is idle when nothing happens, thinking while a reply streams", () => {
    expect(mood(ready)).toBe("idle");
    expect(mood({ ...ready, status: "streaming" })).toBe("thinking");
  });

  it("acts while a step runs, and waits while a card is open", () => {
    expect(mood({ ...ready, status: "streaming", working: 1 })).toBe("acting");
    expect(mood({ ...ready, approvals: [card] })).toBe("waiting");
  });

  it("puts the user's turn first: a waiting card beats a running step and a stream", () => {
    expect(mood({ ...ready, status: "streaming", working: 2, approvals: [card] })).toBe("waiting");
  });

  it("is away when Enzo can't be reached, whatever else was going on", () => {
    expect(mood({ ...ready, online: false, approvals: [card], working: 1 })).toBe("away");
    expect(mood({ ...ready, status: "offline", approvals: [card] })).toBe("away");
  });

  it("has a five-cell face for each mood, all different", () => {
    const faces = Object.values(FACE);
    expect(new Set(faces).size).toBe(5);
    for (const face of faces) expect([...face]).toHaveLength(5);
  });

  it("says what the named one is doing", () => {
    expect(moodWords("Jarvis", "waiting")).toBe("Jarvis is waiting for you");
    expect(moodWords("", "thinking")).toBe("Enzo is thinking");
    expect(moodWords("Enzo", "away")).toBe("Enzo can't be reached");
  });
});
