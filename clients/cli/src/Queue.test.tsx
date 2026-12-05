import { describe, expect, it, mock } from "bun:test";
import type { AgentEvent, Playbook } from "@enzo/sdk";
import {
  arrow,
  done,
  enter,
  fakeClient,
  gone,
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
    expect(stop).toHaveBeenCalledWith("c1");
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
