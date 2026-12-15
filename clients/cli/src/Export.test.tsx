import { describe, expect, it, mock } from "bun:test";
import type { StoredMessage } from "@enzo/sdk";
import { CONVERSATION, enter, fakeClient, memory, screen, settle, until } from "./testing.tsx";

const TRIP: StoredMessage[] = [
  { role: "user", parts: [{ type: "text", text: "Plan a trip to Lisbon" }] },
  { role: "assistant", parts: [{ type: "text", text: "Three days: Alfama first." }] },
];

const FILE = {
  path: "Exports/Plan a trip to Lisbon 2026-12-07.md",
  name: "Plan a trip to Lisbon 2026-12-07.md",
  location: "~/Enzo/Exports/Plan a trip to Lisbon 2026-12-07.md",
  bytes: 2048,
  media_type: "text/markdown",
};

describe("/export (EZ-03)", () => {
  it("saves the chat and shows the file, its size and where it is", async () => {
    const exportConversation = mock(async (_id: string, _zone?: string) => FILE);
    await using s = await screen(fakeClient({ messages: async () => TRIP, exportConversation }), {
      memory: memory("c-trip"),
      start: "last",
      width: 100,
      ready: "Three days: Alfama first.",
    });
    await enter(s, "/export");
    const shown = await until(s, "Also in /library.");
    expect(shown).toContain("▤ Plan a trip to Lisbon 2026-12-07.md · 2.0 KB");
    expect(shown).toContain("~/Enzo/Exports/Plan a trip to Lisbon 2026-12-07.md");
    expect(exportConversation).toHaveBeenCalledWith(
      CONVERSATION.id,
      Intl.DateTimeFormat().resolvedOptions().timeZone,
    );
    await settle(s);
  });

  it("says why when there is nothing to export yet", async () => {
    const exportConversation = mock(async () => FILE);
    await using s = await screen(fakeClient({ exportConversation }));
    await enter(s, "/export");
    await until(s, "Send a message first: there is nothing to export yet.");
    expect(exportConversation).not.toHaveBeenCalled();
  });
});
