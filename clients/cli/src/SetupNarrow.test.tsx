/** Setup in a narrow window (#422): every choice's name stays whole; its description gives way. */
import { describe, expect, it, mock } from "bun:test";
import { CONNECTIONS, fakeClient, screen, until } from "./testing.tsx";

describe("setup at 40 columns (#422)", () => {
  it("keeps each choice's name whole and cuts only the description", async () => {
    const setup = mock(async () => ({ done: false, finished_at: null, mac: false }));
    const connections = mock(async () => CONNECTIONS.map((c) => ({ ...c, connected: false })));
    await using s = await screen(fakeClient({ setup, connections }), {
      ready: "Set up Enzo",
      width: 40,
      height: 24,
    });
    const frame = await until(s, "3. ");
    for (const name of ["1. Claude API key", "2. Grok (xAI) API key", "3. Skip for now"])
      expect(frame).toContain(name);
    expect(frame).toContain("GitHub"); // the steps wrap; the last one isn't cut either
    // At 100 columns the description still shows beside the name.
    await using wide = await screen(fakeClient({ setup, connections }), {
      ready: "Set up Enzo",
      width: 100,
    });
    expect(await until(wide, "1. Claude API key")).toContain("paste a key (hidden)");
  });
});
