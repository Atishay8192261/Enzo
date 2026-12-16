import { describe, expect, it, mock } from "bun:test";
import type { ChatSummary } from "@enzo/sdk";
import {
  arrow,
  CONVERSATION,
  enter,
  fakeClient,
  idea,
  memory,
  press,
  screen,
  settle,
  until,
} from "./testing.tsx";

const MINE = idea({ id: 2, text: "Learn the cello" });
const SUGGESTED = idea({
  id: 5,
  text: "Make a playbook for “tally my receipts”",
  why: "You asked for this 3 times (before: Sun 2026-11-22, Sun 2026-11-29).",
  source: "enzo",
});

describe("/ideas in the terminal (ADR 0059)", () => {
  it("lists ideas with Enzo's reasons, and starting one puts it in a new chat's message box", async () => {
    const closeIdea = mock(async (id: number, status: "started" | "dismissed") =>
      idea({ ...(id === 5 ? SUGGESTED : MINE), status }),
    );
    await using s = await screen(fakeClient({ ideas: async () => [SUGGESTED, MINE], closeIdea }), {
      width: 120,
    });
    await enter(s, "/ideas");
    const list = await until(s, "Your ideas: pick one");
    expect(list).toContain("Make a playbook for “tally my receipts” · Enzo's suggestion");
    expect(list).toContain("Learn the cello · yours, just now");
    expect(list.indexOf("tally my receipts")).toBeLessThan(list.indexOf("Learn the cello"));

    await press(s, "RETURN");
    const item = await until(s, "What to do with it?");
    expect(item).toContain("Why: You asked for this 3 times");
    await press(s, "RETURN"); // "Start it" is first
    const started = await until(s, "Make a playbook for “tally my receipts”");
    expect(closeIdea).toHaveBeenCalledWith(5, "started");
    expect(started).not.toContain("What to do with it?");
    // In the message box, to read and send: nothing was sent.
    expect(started).toContain("❯ Make a playbook for “tally my receipts”");
  });

  it("dismisses an idea, and says Enzo won't suggest its own again", async () => {
    const closeIdea = mock(async (_id: number, status: "started" | "dismissed") =>
      idea({ ...SUGGESTED, status }),
    );
    await using s = await screen(fakeClient({ ideas: async () => [SUGGESTED], closeIdea }), {
      width: 120,
    });
    await enter(s, "/ideas");
    await until(s, "Your ideas: pick one");
    await press(s, "RETURN");
    await until(s, "What to do with it?");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Dismissed: Make a playbook for “tally my receipts”. Enzo won't suggest it");
    expect(closeIdea).toHaveBeenCalledWith(5, "dismissed");
  });

  it("keeps a typed idea, says when there are none, and shows the closed ones", async () => {
    const addIdea = mock(async (text: string) => idea({ text }));
    const ideas = mock(async (which?: "open" | "closed") =>
      which === "closed"
        ? [idea({ ...MINE, status: "started" }), idea({ ...SUGGESTED, status: "dismissed" })]
        : [],
    );
    await using s = await screen(fakeClient({ ideas, addIdea }), { width: 120 });
    await enter(s, "/ideas");
    await until(s, "No ideas yet. Say “idea: …” in any chat");
    await enter(s, "/ideas add Visit the glass museum");
    await until(s, "Kept in your ideas: “Visit the glass museum”");
    expect(addIdea).toHaveBeenCalledWith("Visit the glass museum");
    await enter(s, "/ideas done");
    const done = await until(s, "(Enzo's suggestion)");
    expect(done).toMatch(/started +Learn the cello/);
    expect(done).toMatch(/dismissed +Make a playbook/);
    await enter(s, "/ideas maybe");
    await until(s, "Usage: /ideas [add <idea> | done]");
  });
});

describe("the main chat in the terminal (spec §10.2, ADR 0059)", () => {
  it("/main opens it, /pin makes this chat the main one, and /chats lists it first", async () => {
    const conversation = mock(async (id: string) => ({
      ...CONVERSATION,
      id,
      title: id === "main-chat" ? "Main chat" : "Trip",
      pinned: id === "main-chat",
    }));
    const pinConversation = mock(async () => {});
    const past: ChatSummary[] = [
      {
        id: "main-chat",
        title: "Main chat",
        brain: null,
        created_at: new Date().toISOString(),
        last_active: new Date().toISOString(),
        messages: 0,
        pinned: true,
      },
    ];
    await using s = await screen(
      fakeClient({ conversation, pinConversation, conversations: async () => past }),
      { width: 120 },
    );
    await enter(s, "/pin");
    await until(s, "Send a message first");
    expect(pinConversation).not.toHaveBeenCalled();

    await enter(s, "/main");
    await until(s, "Your main chat: one long-running chat for everything.");
    await until(s, "(•‿•) ENZO  │  Main chat");
    expect(conversation).toHaveBeenCalledWith("main-chat");
    await enter(s, "/pin");
    await until(s, "This is now your main chat");
    expect(pinConversation).toHaveBeenCalledWith("main-chat");

    await enter(s, "/chats");
    const list = await until(s, "★ Main chat");
    expect(list).toContain("main chat · ");
    await settle(s);
  });

  it("shows a long idea whole before you pick what to do with it", async () => {
    const long = idea({
      id: 7,
      text: "Learn to make sourdough with a starter from scratch, then bake a loaf every Sunday for the family lunch at noon",
    });
    await using s = await screen(fakeClient({ ideas: async () => [long] }), { width: 120 });
    await enter(s, "/ideas");
    await until(s, "Your ideas: pick one");
    await press(s, "RETURN");
    const item = await until(s, "What to do with it?");
    expect(item).toContain("for the family lunch at noon"); // the end, which the list row cuts
  });

  it("keeps the idea open when its new chat can't be made", async () => {
    const closeIdea = mock(async (_id: number, status: "started" | "dismissed") =>
      idea({ ...MINE, status }),
    );
    const createConversation = mock(async () => {
      throw new Error("offline");
    });
    await using s = await screen(
      fakeClient({
        ideas: async () => [MINE],
        closeIdea,
        createConversation,
        conversation: async () => ({ ...CONVERSATION, id: "c-old" }),
      }),
      { width: 120, memory: memory("c-old"), start: "last" },
    );
    await settle(s, 300);
    await enter(s, "/ideas");
    await until(s, "Your ideas: pick one");
    await press(s, "RETURN");
    await until(s, "What to do with it?");
    await press(s, "RETURN"); // Start it
    await until(s, "Couldn't open a new chat, so the idea stays in /ideas");
    expect(createConversation).toHaveBeenCalled();
    expect(closeIdea).not.toHaveBeenCalled();
  });
});
