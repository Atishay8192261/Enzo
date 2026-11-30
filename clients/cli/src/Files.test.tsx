import { describe, expect, it } from "bun:test";
import type { StoredMessage } from "@enzo/sdk";
import { done, enter, events, fakeClient, memory, screen, sender, until } from "./testing.tsx";

const PLAN = {
  path: "notes/plan.md",
  name: "plan.md",
  location: "~/Enzo/notes/plan.md",
  bytes: 4200,
  media_type: "text/markdown",
};

describe("files a reply made (ADR 0038)", () => {
  it("arrive under the reply that says they are ready, with where they are", async () => {
    const send = sender(() => events(done({ text: "Your plan is ready.", files: [PLAN] })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "write my plan");
    const frame = await until(s, "▤ plan.md · 4.2 KB");
    const rows = frame.split("\n");
    const at = rows.findIndex((r) => r.includes("▤ plan.md"));
    expect(rows.findIndex((r) => r.includes("Your plan is ready."))).toBeLessThan(at);
    // The path is on its own line, so it can be copied whole.
    expect(rows[at + 1]?.trim()).toBe("~/Enzo/notes/plan.md");
  });

  it("stay with their reply when the chat is reopened", async () => {
    const messages = async (): Promise<StoredMessage[]> => [
      { role: "user", parts: [{ type: "text", text: "write my plan" }] },
      { role: "assistant", parts: [{ type: "text", text: "Ready." }], files: [PLAN] },
    ];
    await using s = await screen(fakeClient({ messages }), {
      memory: memory("c1"),
      start: "last",
      ready: "",
    });
    const frame = await until(s, "▤ plan.md");
    expect(frame).toContain("~/Enzo/notes/plan.md");
  });
});
