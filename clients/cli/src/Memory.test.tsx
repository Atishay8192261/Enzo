import { describe, expect, it, mock } from "bun:test";
import type { MemoryList, Remembered } from "@enzo/sdk";
import { act } from "react";
import { enter, fakeClient, gone, press, screen, settle, until } from "./testing.tsx";

const SEATS: Remembered = {
  id: 2,
  text: "Prefers aisle seats on flights.",
  kind: "preference",
  about: null,
  said_by: "user",
  happened_on: null,
  learned_at: "2026-11-20T10:00:00Z",
  chat: "Trip to NYC",
  conversation_id: "c-trip",
  source: "you said, 20 Nov 2026, in “Trip to NYC”",
  quiet: false,
};
const SISTER: Remembered = {
  ...SEATS,
  id: 3,
  text: "Sister, lives in Austin.",
  kind: "person",
  about: "Priya",
  said_by: "inferred",
  source: "Enzo inferred, 20 Nov 2026",
};
const KNOWN: MemoryList = { memories: [SEATS, SISTER], file: "~/Enzo/Memory.md" };

describe("/memory (spec §6.2, §15.2)", () => {
  it("lists what Enzo remembers by kind, each with where it came from", async () => {
    await using s = await screen(fakeClient({ memories: async () => KNOWN }), { height: 40 });
    await enter(s, "/memory");
    const card = await until(s, "Preferences");
    expect(card).toContain("• Prefers aisle seats on flights.");
    expect(card).toContain("you said, 20 Nov 2026, in “Trip to NYC” · #2");
    expect(card).toContain("People");
    expect(card).toContain("• Priya: Sister, lives in Austin.");
    expect(card).toContain("Enzo inferred, 20 Nov 2026 · #3"); // an inference is labelled so
    expect(card).toContain("To change one, just tell Enzo. /forget removes one.");
    const rows = card.split("\n").map((r) => r.replaceAll("│", "").trim());
    expect(rows).toContain("~/Enzo/Memory.md"); // whole, on its own line
    expect(card.indexOf("Preferences")).toBeLessThan(card.indexOf("People"));
  });

  it("says whether it also finds things by meaning (ADR 0030)", async () => {
    const search =
      "Enzo also finds memories and past chats by meaning, with a model on this computer (nothing is sent anywhere): 12 pieces indexed.";
    await using s = await screen(fakeClient({ memories: async () => ({ ...KNOWN, search }) }), {
      height: 40,
    });
    await enter(s, "/memory");
    const card = await until(s, "Preferences");
    const flat = card
      .split("\n")
      .map((r) => r.replaceAll("│", "").trim())
      .join(" ");
    expect(flat).toContain("finds memories and past chats by meaning");
    expect(flat).toContain("12 pieces indexed.");
    expect(flat.indexOf("~/Enzo/Memory.md")).toBeLessThan(flat.indexOf("by meaning"));
  });

  it("says how to teach it when it remembers nothing yet", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/memory");
    const card = await until(
      s,
      "Enzo remembers nothing yet. Tell it something, like “remember I prefer",
    );
    expect(card).toContain("A copy you can read and edit by hand:");
  });
});

describe("/forget", () => {
  it("asks first; keeping it is the first choice", async () => {
    const forgetMemory = mock(async (_id: number) => {});
    await using s = await screen(fakeClient({ memories: async () => KNOWN, forgetMemory }));
    await enter(s, "/forget");
    const list = await until(s, "Forget which memory?");
    expect(list).toContain("Prefers aisle seats on flights.");
    expect(list).toContain("Priya: Sister, lives in Austin.");
    await press(s, "RETURN"); // the newest: the seats
    await until(s, "Forget this?");
    await press(s, "RETURN"); // the first choice: keep it
    await gone(s, "Forget this?");
    expect(forgetMemory).not.toHaveBeenCalled();

    await enter(s, "/forget");
    await until(s, "Forget which memory?");
    await act(async () => {
      s.mockInput.pressArrow("down"); // the sister
    });
    await press(s, "RETURN");
    await until(s, "Yes, forget “Priya: Sister, lives in Austin.”");
    await act(async () => {
      s.mockInput.pressArrow("down");
    });
    await press(s, "RETURN");
    await until(s, "Forgot “Priya: Sister, lives in Austin.”.");
    expect(forgetMemory).toHaveBeenCalledWith(3);
  });

  it("says when there is nothing to forget, or no such memory", async () => {
    const forgetMemory = mock(async (_id: number) => {});
    await using s = await screen(fakeClient({ forgetMemory }));
    await enter(s, "/forget");
    await until(s, "Enzo remembers nothing yet, so there is nothing to forget.");
    await enter(s, "/forget 9");
    await until(s, "Enzo has no memory #9. /memory lists them.");
    await enter(s, "/forget abc");
    await until(s, "Usage: /forget");
    await enter(s, "/forget confirm"); // nothing was being asked about: nothing happens
    const frame = await settle(s, 200);
    expect(frame).not.toContain("/forget confirm");
    expect(forgetMemory).not.toHaveBeenCalled();
  });
});

describe("/memory sensitive (ADR 0089)", () => {
  it("shows the switch, and on or off sets it", async () => {
    const sensitiveTopics = mock(async () => ({
      on: false,
      words: "Enzo remembers sensitive topics like any other.",
    }));
    const setSensitiveTopics = mock(async (on: boolean) => ({
      on,
      words: on ? "Enzo keeps sensitive topics out of memory." : "Enzo remembers them again.",
    }));
    await using s = await screen(fakeClient({ sensitiveTopics, setSensitiveTopics }), {
      height: 40,
    });
    await enter(s, "/memory sensitive");
    await until(s, "Enzo remembers sensitive topics like any other.");
    expect(setSensitiveTopics).not.toHaveBeenCalled();
    await enter(s, "/memory sensitive on");
    await until(s, "Enzo keeps sensitive topics out of memory.");
    expect(setSensitiveTopics).toHaveBeenCalledWith(true);
    await enter(s, "/memory sensitive off");
    await until(s, "Enzo remembers them again.");
    expect(setSensitiveTopics).toHaveBeenLastCalledWith(false);
    await enter(s, "/memory sensitive maybe");
    await until(s, "Usage: /memory [import | sensitive [on|off] | quiet <n>");
    expect(setSensitiveTopics).toHaveBeenCalledTimes(2);
  });
});

describe("/memory quiet and unquiet (ADR 0094)", () => {
  it("marks quiet memories in the list", async () => {
    const quietSister = { ...SISTER, quiet: true };
    await using s = await screen(
      fakeClient({ memories: async () => ({ ...KNOWN, memories: [SEATS, quietSister] }) }),
      { height: 40 },
    );
    await enter(s, "/memory");
    const card = await until(s, "Preferences");
    expect(card).toContain("Enzo inferred, 20 Nov 2026 · quiet · #3");
    expect(card).toContain("you said, 20 Nov 2026, in “Trip to NYC” · #2");
    expect(card).toContain("/memory quiet <number>");
  });

  it("turns one off and on by its number, and says what it did", async () => {
    const setMemoryQuiet = mock(async (id: number, quiet: boolean) => ({ ...SISTER, id, quiet }));
    await using s = await screen(fakeClient({ setMemoryQuiet }), { height: 40 });
    await enter(s, "/memory quiet 3");
    await until(s, "Enzo keeps it but will not bring it up");
    expect(setMemoryQuiet).toHaveBeenLastCalledWith(3, true);
    await enter(s, "/memory unquiet 3");
    await until(s, "Enzo may bring it up again");
    expect(setMemoryQuiet).toHaveBeenLastCalledWith(3, false);
    await enter(s, "/memory quiet abc");
    await until(s, "Usage: /memory quiet <number> or /memory unquiet <number>");
    expect(setMemoryQuiet).toHaveBeenCalledTimes(2);
  });
});

describe("/memory always (ADR 0121)", () => {
  it("marks what is always in mind in the list, and says how to stop it", async () => {
    const nuts = { ...SEATS, text: "Is allergic to nuts.", always: "safety" as const };
    await using s = await screen(
      fakeClient({ memories: async () => ({ ...KNOWN, memories: [nuts, SISTER] }) }),
      { height: 40 },
    );
    await enter(s, "/memory");
    const card = await until(s, "Is allergic to nuts.");
    expect(card).toContain("in “Trip to NYC” · always in mind · #2");
    expect(card).toContain("/memory always <number> off");
  });

  it("takes one off and puts it back by its number", async () => {
    const setMemoryAlways = mock(async (id: number, _always: boolean) => ({ ...SISTER, id }));
    await using s = await screen(fakeClient({ setMemoryAlways }), { height: 40 });
    await enter(s, "/memory always 3 off");
    await until(s, "only when you talk about it");
    expect(setMemoryAlways).toHaveBeenLastCalledWith(3, false);
    await enter(s, "/memory always 3");
    await until(s, "Enzo keeps memory #3 in mind in every chat");
    expect(setMemoryAlways).toHaveBeenLastCalledWith(3, true);
    await enter(s, "/memory always 3 on");
    await until(s, "Usage: /memory always <number>");
    expect(setMemoryAlways).toHaveBeenCalledTimes(2);
  });
});
