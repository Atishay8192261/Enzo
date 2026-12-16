import { describe, expect, it, mock, spyOn } from "bun:test";
import type { Feed, FeedItem, GatewayEvent } from "@enzo/sdk";
import {
  CONVERSATION,
  enter,
  fakeClient,
  gone,
  press,
  screen,
  settle,
  type,
  until,
} from "./testing.tsx";

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

const REMINDER: FeedItem = {
  kind: "reminder",
  outcome: "delivered",
  task: null,
  text: "Water the plants",
  late: false,
  due: "Thu 09:00",
  at: ago(90),
  conversation_id: "c-home",
  chat_title: "Home",
  chat_id: null,
  needs_you: false,
  new: false,
};
const WAITING: FeedItem = {
  ...REMINDER,
  kind: "task",
  outcome: "needs_approval",
  task: "Book the cheapest fare to Lisbon",
  text: "",
  at: ago(5),
  conversation_id: "c-trip",
  chat_title: "Trip to Lisbon",
  chat_id: "c-task",
  needs_you: true,
  new: true,
};

const feedOf = (items: FeedItem[]): Feed => ({
  items,
  unread: items.filter((i) => i.new).length,
  seen_at: null,
});

describe("/feed in the terminal (spec §10.1)", () => {
  it("says what is new, lists it newest first, and Enter opens the chat it arrived in", async () => {
    // Two items from the same chat open the same chat: both are listed.
    const earlier = {
      ...REMINDER,
      text: "Pack the charger",
      at: ago(60 * 26),
      conversation_id: "c-trip",
    };
    const feed = mock(async () => feedOf([WAITING, REMINDER, earlier]));
    const feedSeen = mock(async () => feedOf([{ ...WAITING, new: false }, REMINDER, earlier]));
    const conversation = mock(async (id: string) => ({
      ...CONVERSATION,
      id,
      title: "Trip to Lisbon",
    }));
    const messages = async () => [
      { role: "user" as const, parts: [{ type: "text" as const, text: "Find me a fare" }] },
      { role: "assistant" as const, parts: [{ type: "text" as const, text: "I'll check daily." }] },
    ];
    await using s = await screen(fakeClient({ feed, feedSeen, conversation, messages }), {
      width: 120,
    });
    // The status bar says something new arrived while the user was away.
    await until(s, "1 new in /feed");

    const errors = spyOn(console, "error");
    await enter(s, "/feed");
    const list = await until(s, "What Enzo did on its own");
    // Each row is its own, even when two open the same chat (React keeps them apart).
    expect(errors.mock.calls.flat().join(" ")).not.toContain("same key");
    errors.mockRestore();
    // The words are cut, never where and when.
    expect(list).toMatch(/● Book the cheapest fare to .+… · in “Trip to Lisbon” · 5 min ago +│/);
    expect(list).toContain("  Reminder: Water the plants · in “Home” · 2 h ago");
    expect(list).toContain("  Reminder: Pack the charger · in “Home” · yesterday");
    expect(list.indexOf("Book the cheapest")).toBeLessThan(list.indexOf("Water the plants"));
    expect(list.indexOf("Water the plants")).toBeLessThan(list.indexOf("Pack the charger"));
    // Looking at it marks it seen, up to the newest item shown.
    expect(feedSeen).toHaveBeenCalledWith(WAITING.at);
    await gone(s, "1 new in /feed");

    await press(s, "RETURN");
    const opened = await until(s, "I'll check daily.");
    expect(conversation).toHaveBeenCalledWith("c-trip");
    expect(opened).toContain("(•‿•) ENZO  │  Trip to Lisbon");
    expect(opened).not.toContain("What Enzo did on its own");
  });

  it("cuts a long chat name before the words, so a reminder still says what it is", async () => {
    // Two chats with the same long first line each set the same reminder (a live run, 100 wide).
    const named = "set a goal: half marathon by March";
    const stretch = { ...REMINDER, text: "Stretch your legs", at: ago(8), chat_title: named };
    const feed = mock(async () => feedOf([stretch, { ...stretch, conversation_id: "c-two" }]));
    await using s = await screen(fakeClient({ feed }), { width: 100 });
    await enter(s, "/feed");
    const list = await until(s, "What Enzo did on its own");
    const rows = list.split("\n").filter((l) => l.includes("Reminder:"));
    expect(rows.length).toBe(2);
    for (const row of rows) {
      expect(row).toContain("Reminder: Stretch your legs · in “set a goal: half ma…” · 8 min ago");
    }
    // A word the cut left out still finds the row.
    await type(s, "March");
    await settle(s, 100);
    expect(await until(s, "Reminder: Stretch your legs")).not.toContain("Nothing matches");
  });

  it("says so when there is nothing yet, and the bar says nothing", async () => {
    await using s = await screen(fakeClient({}));
    await enter(s, "/feed");
    const frame = await until(s, "Nothing yet. Reminders, scheduled reports, watches");
    expect(frame).not.toContain("in /feed");
  });

  it("counts again when news arrives while the app is open", async () => {
    let now = feedOf([REMINDER]);
    const feed = mock(async () => now);
    let push: (event: GatewayEvent) => void = () => {};
    async function* events(signal?: AbortSignal): AsyncGenerator<GatewayEvent> {
      while (!signal?.aborted) {
        yield await new Promise<GatewayEvent>((resolve) => {
          push = resolve;
        });
      }
    }
    await using s = await screen(fakeClient({ feed, events }), { width: 120 });
    expect(await until(s, "Message Enzo")).not.toContain("in /feed");
    await settle(s, 100);
    now = feedOf([WAITING, REMINDER]);
    push({
      kind: "task",
      task: 3,
      conversation_id: "c-trip",
      chat_id: "c-task",
      outcome: "needs_approval",
      words: "Book the cheapest fare to Lisbon: it waits for your approval in its own chat.",
    } as GatewayEvent);
    await until(s, "1 new in /feed");
  });
});
