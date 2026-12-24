import { describe, expect, it, mock } from "bun:test";
import type { AboutYou, AgentEvent, Playbook } from "@enzo/sdk";
import { act } from "react";
import {
  arrow,
  done,
  enter,
  fakeClient,
  gone,
  paste,
  press,
  screen,
  sender,
  settle,
  type,
  until,
} from "./testing.tsx";

/** A reply that streams a first word, then waits until `finish` (with its last events). */
function held() {
  let finish: (...last: AgentEvent[]) => void = () => {};
  let calls = 0;
  const send = sender(() => {
    calls += 1;
    if (calls > 1)
      return (async function* () {
        yield done({ text: "Next one done." });
      })();
    return (async function* () {
      yield { type: "text" as const, text: "Working on it" };
      const last = await new Promise<AgentEvent[]>((r) => {
        finish = (...events) => r(events);
      });
      yield* last;
    })();
  });
  return { send, finish: (...last: AgentEvent[]) => finish(...last) };
}

describe("a message sent while Enzo works (ADR 0060)", () => {
  it("↑ takes the waiting message back to edit; nothing is sent then", async () => {
    const { send, finish } = held();
    await using s = await screen(fakeClient({ send }));
    await enter(s, "first");
    await until(s, "Working on it");
    await enter(s, "make it short");
    await until(s, "Waiting to send: make it short");
    await arrow(s, "up");
    const frame = await gone(s, "Waiting to send");
    expect(frame).toContain("❯ make it short"); // back in the input, to edit
    finish(done({ text: "Working on it" }));
    await settle(s, 300);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("removing a taken-back @ reference keeps the file out of the resend", async () => {
    const { send, finish } = held();
    const path = "notes/plan.md";
    const findFiles = mock(async () => [{ path, where: "Enzo folder" }]);
    await using s = await screen(fakeClient({ send, findFiles }), { height: 40 });
    await enter(s, "first");
    await until(s, "Working on it");
    await type(s, "read @pl");
    await until(s, `@${path}`);
    await press(s, "TAB");
    await press(s, "RETURN");
    await until(s, "Waiting to send");
    await arrow(s, "up");
    const draft = await gone(s, "Waiting to send");
    expect(draft).toContain(`❯ read @${path}`);
    expect(draft).not.toContain("Attached:");
    await act(async () => {
      for (let i = 0; i < ` @${path}`.length; i++) s.mockInput.pressBackspace();
      s.mockInput.pressEnter();
    });
    finish(done({ text: "First done." }));
    await until(s, "Next one done.");
    expect(send.mock.calls[1]?.[1]).toBe("read");
  });

  it("does not attach an identical hand-typed mention when the picked occurrence is removed", async () => {
    const { send, finish } = held();
    const path = "notes/plan.md";
    const findFiles = mock(async (query: string) =>
      query === "pl" ? [{ path, where: "Enzo folder" }] : [],
    );
    await using s = await screen(fakeClient({ send, findFiles }), { height: 40 });
    await enter(s, "first");
    await until(s, "Working on it");
    await enter(s, `manual @${path}`);
    await type(s, "picked @pl");
    await until(s, `@${path}  Enzo folder`);
    await press(s, "TAB");
    await press(s, "RETURN");
    await until(s, "Waiting to send");
    await arrow(s, "up");
    await gone(s, "Waiting to send");
    await act(async () => {
      for (let i = 0; i < `\n\npicked @${path}`.length; i++) s.mockInput.pressBackspace();
      s.mockInput.pressEnter();
    });
    finish(done({ text: "First done." }));
    await until(s, "Next one done.");
    expect(send.mock.calls[1]?.[1]).toBe(`manual @${path}`);
  });

  it("takes back images from several waiting messages and gives their tags distinct numbers", async () => {
    const { send, finish } = held();
    let count = 0;
    const uploadImage = mock(async () => {
      const n = ++count;
      return {
        id: `img_${n}`,
        name: `shot${n}.png`,
        width: 20,
        height: 10,
        bytes: 100,
        media_type: "image/png",
        stripped: [],
      };
    });
    await using s = await screen(fakeClient({ send, uploadImage }), {
      readClipboard: async () => ({ bytes: new Uint8Array([1, 2, 3]), type: "image/png" }),
    });
    await enter(s, "first");
    await until(s, "Working on it");
    await press(s, "v", { ctrl: true });
    await until(s, "▣ [Image 1] shot1.png");
    await enter(s, "compare");
    await press(s, "v", { ctrl: true });
    await until(s, "▣ [Image 1] shot2.png");
    const literal = "with this: [Image 1]\nline two\nline three";
    await paste(s, literal);
    await press(s, "RETURN");
    await arrow(s, "up");
    const restored = await gone(s, "Waiting to send");
    expect(restored).toContain("[Image 1] shot1.png");
    expect(restored).toContain("[Image 2] shot2.png");
    await enter(s, " too");
    finish(done({ text: "First done." }));
    await until(s, "Next one done.");
    expect(send.mock.calls[1]?.[1]).toBe(`[Image 1] compare\n\n[Image 2] ${literal} too`);
    expect(send.mock.calls[1]?.[2]).toMatchObject({ images: ["img_1", "img_2"] });
    expect(uploadImage).toHaveBeenCalledTimes(2);
  });

  it("esc stops the reply and sends the waiting message at once", async () => {
    const { send, finish } = held();
    const stop = mock(async () => {
      finish(done({ stop: "cancelled", text: "Working on it" }));
      return true;
    });
    await using s = await screen(fakeClient({ send, stop }));
    await enter(s, "write a long story");
    await until(s, "Working on it");
    await enter(s, "no, a haiku instead");
    await until(s, "Waiting to send");
    await press(s, "ESCAPE");
    await until(s, "your waiting message goes next");
    await until(s, "Next one done.");
    expect(stop).toHaveBeenCalledWith("c1", { replyOnly: true }); // helpers go on
    expect(send.mock.calls[1]?.[1]).toBe("no, a haiku instead");
  });

  it("waits for an approval card to be answered first", async () => {
    const { send, finish } = held();
    const decide = mock(async () => {});
    const resume = () =>
      (async function* () {
        yield done({ text: "Deleted it." });
      })();
    await using s = await screen(fakeClient({ send, decide, resume }), { height: 40 });
    await enter(s, "clean up");
    await until(s, "Working on it");
    await enter(s, "then list what is left");
    await until(s, "Waiting to send");
    finish(
      {
        type: "approval_needed",
        id: "a1",
        tool: "delete_file",
        summary: "Delete plan.md",
        detail: null,
        arguments: { path: "plan.md" },
        privacy: [],
        session: null,
        always_asks: null,
      },
      done({ stop: "approval_pending", text: "Waiting" }),
    );
    await until(s, "Approve this action?");
    await settle(s, 100);
    expect(send).toHaveBeenCalledTimes(1); // the card first
    expect(s.captureCharFrame()).toContain("Waiting to send");
    await enter(s, "y");
    await until(s, "Next one done.");
    expect(decide).toHaveBeenCalledWith("c1", "a1", true, false);
    expect(send.mock.calls[1]?.[1]).toBe("then list what is left");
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
