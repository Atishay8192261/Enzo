import { describe, expect, it, mock } from "bun:test";
import { FakeLine } from "@enzo/chat/testing";
import type { AboutYou, Playbook } from "@enzo/sdk";
import { act } from "react";
import {
  arrow,
  enter,
  fakeClient,
  gone,
  paste,
  press,
  type Screen,
  screen,
  sender,
  settle,
  type,
  until,
} from "./testing.tsx";

/** The app on a chat whose waiting line is the fake gateway's, busy with a first message. */
async function busy(
  overrides: Parameters<typeof fakeClient>[0] = {},
  options: Parameters<typeof screen>[1] = {},
) {
  const line = new FakeLine();
  const client = fakeClient({
    ...line.client(),
    events: (signal, opened) => line.events(signal, opened),
    ...overrides,
  });
  const s = await screen(client, { height: 40, ...options });
  await enter(s, "first");
  await act(async () => line.say("Working on it"));
  await until(s, "Working on it");
  return { s, line, client };
}

/** Wait until the gateway holds these messages, in this order. */
async function held(s: Screen, line: FakeLine, ...texts: string[]) {
  for (let n = 0; n < 60; n++) {
    if (line.waiting.map((w) => w.text).join("|") === texts.join("|")) return;
    await settle(s);
  }
  expect(line.waiting.map((w) => w.text)).toEqual(texts);
}

describe("what waits while Enzo works (ADR 0117)", () => {
  it("enter adds it to the job, ctrl+s sends it later, and the chat says when Enzo got it", async () => {
    const { s, line } = await busy();
    await using _ = s;
    expect(s.captureCharFrame()).toContain(
      "enter adds it to this job · ctrl+s sends it later · esc stops",
    );
    await enter(s, "no museums");
    await type(s, "the same in French");
    await press(s, "s", { ctrl: true });
    await held(s, line, "no museums", "the same in French");
    const frame = await until(s, "↳ Waiting (2)");
    expect(frame).toMatch(/1 {2}no museums {11}joins this job after its current step/);
    expect(frame).toMatch(/2 {2}the same in French {3}goes when Enzo is done/);
    await act(async () => {
      line.step("Reading");
      line.stepDone("Reading");
    });
    await until(s, "Enzo got this while working");
    await until(s, "↳ Waiting (1)");
    await act(async () => line.finish("A weekend."));
    await gone(s, "↳ Waiting");
    await act(async () => line.finish("Un week-end."));
    await until(s, "Un week-end.");
    expect(line.got).toEqual(["first", "no museums", "the same in French"]);
  });

  it("↑ picks one, enter takes it back to edit; nothing is sent then", async () => {
    const { s, line } = await busy();
    await using _ = s;
    await enter(s, "make it short");
    await held(s, line, "make it short");
    await arrow(s, "up");
    await until(s, "› 1  make it short");
    await press(s, "RETURN");
    const frame = await gone(s, "↳ Waiting");
    expect(frame).toContain("❯ make it short"); // back in the input, to edit
    await act(async () => line.finish("Done."));
    await settle(s, 100);
    expect(line.got).toEqual(["first"]);
  });

  it("shift+↑ and shift+↓ move the picked one, del removes it, ↓ leaves the list", async () => {
    const { s, line } = await busy();
    await using _ = s;
    for (const text of ["one", "two", "three"]) await enter(s, text);
    await held(s, line, "one", "two", "three");
    await arrow(s, "up");
    await until(s, "› 3  three");
    await arrow(s, "up", { shift: true });
    await held(s, line, "one", "three", "two");
    await until(s, "› 2  three");
    await arrow(s, "down", { shift: true });
    await held(s, line, "one", "two", "three");
    await arrow(s, "up");
    await until(s, "› 2  two");
    await press(s, "DELETE");
    await held(s, line, "one", "three");
    await until(s, "› 2  three");
    await press(s, "BACKSPACE"); // the delete key of a Mac
    await held(s, line, "one");
    await until(s, "› 1  one");
    await arrow(s, "down");
    await gone(s, "›");
    await enter(s, "typed as always");
    await held(s, line, "one", "typed as always");
  });

  it("typing goes to the box, whatever is picked", async () => {
    const { s, line } = await busy();
    await using _ = s;
    await enter(s, "one");
    await held(s, line, "one");
    await arrow(s, "up");
    await until(s, "› 1  one");
    await enter(s, "two");
    await held(s, line, "one", "two");
  });

  it("another window's message is edited with its images, and says so when Enzo has it", async () => {
    const { s, line } = await busy();
    await using _ = s;
    await act(async () => {
      line.other("theirs", "look at this");
      const [w] = line.waiting;
      if (w) w.images = ["img_9"];
    });
    await until(s, "look at this");
    await arrow(s, "up");
    await press(s, "RETURN");
    await gone(s, "↳ Waiting");
    expect(await settle(s)).toContain("look at this [Image 1]");
    await enter(s, "please");
    await held(s, line, "look at this [Image 1]please");
    expect(line.waiting[0]?.images).toEqual(["img_9"]);
  });

  it("a taken-back @ reference that is removed keeps the file out of the message", async () => {
    const path = "notes/plan.md";
    const findFiles = mock(async (query: string) =>
      query === "pl" ? [{ path, where: "Enzo folder" }] : [],
    );
    const { s, line } = await busy({ findFiles });
    await using _ = s;
    await type(s, "read @pl");
    await until(s, `@${path}  Enzo folder`);
    await press(s, "TAB");
    await press(s, "RETURN");
    await held(s, line, `read @${path}\n\nAttached: ${path}`);
    await arrow(s, "up");
    await press(s, "RETURN");
    const draft = await gone(s, "↳ Waiting");
    expect(draft).toContain(`❯ read @${path}`);
    expect(draft).not.toContain("Attached:");
    await act(async () => {
      for (let i = 0; i < ` @${path}`.length; i++) s.mockInput.pressBackspace();
      s.mockInput.pressEnter();
    });
    await held(s, line, "read");
  });

  it("takes an image and a long paste back as they were written", async () => {
    const uploadImage = mock(async () => ({
      id: "img_1",
      name: "shot1.png",
      width: 20,
      height: 10,
      bytes: 100,
      media_type: "image/png",
      stripped: [],
    }));
    const { s, line } = await busy(
      { uploadImage },
      { readClipboard: async () => ({ bytes: new Uint8Array([1, 2, 3]), type: "image/png" }) },
    );
    await using _ = s;
    await press(s, "v", { ctrl: true });
    await until(s, "▣ [Image 1] shot1.png");
    const literal = "with this:\nline two\nline three";
    await paste(s, literal);
    await press(s, "RETURN");
    await held(s, line, `[Image 1] ${literal}`);
    await arrow(s, "up");
    await press(s, "RETURN");
    expect(await gone(s, "↳ Waiting")).toContain("[Image 1] shot1.png");
    await enter(s, " too");
    await held(s, line, `[Image 1] ${literal} too`);
    expect(line.waiting[0]?.images).toEqual(["img_1"]);
    expect(uploadImage).toHaveBeenCalledTimes(1);
  });

  it("esc stops Enzo and its helpers, and what waits goes next", async () => {
    const { s, line } = await busy();
    await using _ = s;
    await enter(s, "no, a haiku instead");
    await held(s, line, "no, a haiku instead");
    await press(s, "ESCAPE");
    await until(s, "what waits goes next");
    await act(async () => line.finish("A haiku."));
    await until(s, "A haiku.");
    expect(line.stops[0]?.replyOnly).toBeUndefined(); // helpers stop too
    expect(line.got).toEqual(["first", "no, a haiku instead"]);
  });

  it("out of reach: the message stays with the reason, and goes when Enzo is back", async () => {
    const { s, line } = await busy({}, { healthEveryMs: 40 });
    await using _ = s;
    line.down = true;
    await enter(s, "and tea");
    await until(s, "not sent: Enzo can't be reached right now.");
    line.down = false;
    await held(s, line, "and tea");
    await until(s, "joins this job after its current step");
  });

  it("a narrow terminal cuts the words, never the list", async () => {
    const { s, line } = await busy({}, { width: 60 });
    await using _ = s;
    await enter(s, "a rather long message that has no room on one line of this terminal");
    await held(s, line, "a rather long message that has no room on one line of this terminal");
    const frame = await until(s, "↳ Waiting (1)");
    expect(frame).toMatch(/1 {2}a rather long message that.*… {3}joins this job/);
    expect(frame).toContain("↑ pick · enter edit · shift+↑↓ move · del remove");
    expect(frame).toContain("enter adds it to this job · ctrl+s later · esc stops");
  });
});

const DIGEST: Playbook = {
  name: "weekly-digest",
  title: "Weekly inbox digest",
  when: "the user asks for the week's email",
  source: "yours",
  replaces_builtin: false,
  location: "~/.config/enzo/skills/weekly-digest.md",
  problem: null,
};
const HELP: Playbook = { ...DIGEST, name: "help", title: "Helping out" };
const BROKEN: Playbook = { ...DIGEST, name: "broken-one", title: null, problem: "no --- line" };

describe("playbooks as commands (ADR 0060)", () => {
  it("lists playbooks under /, and /name words sends them as a message", async () => {
    const send = sender();
    const playbooks = async () => ({ folder: "~/x", playbooks: [DIGEST, HELP, BROKEN] });
    await using s = await screen(fakeClient({ send, playbooks }));
    await type(s, "/we");
    const popup = await until(s, "/weekly-digest …");
    expect(popup).toContain("playbook: Weekly inbox digest");
    await press(s, "TAB"); // completes the name; the words for this time go after it
    await enter(s, "this week only");
    await until(s, "/weekly-digest this week only");
    expect(send.mock.calls[0]?.[1]).toBe("/weekly-digest this week only");
    // The app's own commands win, and a playbook that does not load is not offered.
    await type(s, "/b");
    expect(await settle(s)).not.toContain("/broken-one");
    await press(s, "BACKSPACE");
    await press(s, "BACKSPACE");
    await enter(s, "/help");
    await until(s, "commands (tab or enter completes)");
    expect(send).toHaveBeenCalledTimes(1);
  });
});

describe("/about (ADR 0061)", () => {
  it("shows the instructions, or how to write them, and edit opens the file", async () => {
    const about = mock(
      async (): Promise<AboutYou> => ({
        text: "",
        seen: null,
        problem: null,
        location: "~/.config/enzo/about.md",
        limit: 3000,
      }),
    );
    const openAbout = mock(async () => ({ location: "~/.config/enzo/about.md", opened: false }));
    await using s = await screen(fakeClient({ about, openAbout }));
    await enter(s, "/about");
    await until(s, "Nothing about you yet");
    about.mockImplementation(async () => ({
      text: "Always metric units.",
      seen: "h1",
      problem: "it seems to hold a secret",
      location: "~/.config/enzo/about.md",
      limit: 3000,
    }));
    await enter(s, "/about");
    const frame = await until(s, "Always metric units.");
    expect(frame).toContain("Not used: it seems to hold a secret.");
    await enter(s, "/about edit");
    await until(s, "Edit it in any text editor:");
    expect(openAbout).toHaveBeenCalledTimes(1);
  });
});
