import type { ScheduledNotice, StoredMessage } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import { eventText, initialState, noticeText, reduce, scheduledItem, toItems } from "./chat.ts";

const base: ScheduledNotice = {
  kind: "task",
  task: "Look for a table on Friday",
  text: "A table is free at 7pm.",
  due_at: "2026-11-21T17:00:00Z",
  delivered_at: "2026-11-21T17:00:05Z",
  late: false,
  after: 2,
  outcome: "reported",
  due: "Sat 09:00",
  chat_id: "t1",
};

describe("scheduled notices in a chat's timeline (spec §9.3)", () => {
  it("words each outcome, and leaves quiet runs out", () => {
    expect(noticeText(base)).toBe("Look for a table on Friday: A table is free at 7pm.");
    expect(noticeText({ ...base, outcome: "finished" })).toBe(
      "Look for a table on Friday: A table is free at 7pm. Done: it stops now.",
    );
    expect(noticeText({ ...base, outcome: "needs_approval" })).toBe(
      "Look for a table on Friday: it waits for your approval in its own chat.",
    );
    expect(noticeText({ ...base, outcome: "failed", text: "No model account." })).toBe(
      "Look for a table on Friday: the run failed. No model account.",
    );
    expect(noticeText({ ...base, outcome: "quiet", text: "Not yet." })).toBeNull();
    const reminder = { ...base, kind: "reminder" as const, task: null, text: "Call mom" };
    expect(noticeText(reminder)).toBe("Reminder: Call mom");
    expect(noticeText({ ...reminder, late: true })).toBe(
      "Reminder: Call mom (late: due Sat 09:00, Enzo wasn't running)",
    );
  });

  it("places them where they arrived and skips the quiet ones", () => {
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "find me a table" }] },
      { role: "assistant", parts: [{ type: "text", text: "Watching for one." }] },
    ];
    const items = toItems(messages, null, [
      { ...base, outcome: "quiet", text: "Not yet.", after: 2 },
      { ...base, after: 2 },
    ]);
    expect(items.map((i) => i.text)).toEqual([
      "find me a table",
      "Watching for one.",
      "⏰ Look for a table on Friday: A table is free at 7pm.",
    ]);
  });
});

describe("watches in a chat (spec §9.4)", () => {
  const watch: ScheduledNotice = {
    ...base,
    kind: "watch",
    task: "the kettle's price",
    text: "the kettle's price: now $39.00, under your $40. That was its last wake.",
  };

  it("shows a watch's report or stop as the gateway words it, with its own sign", () => {
    expect(noticeText(watch)).toBe(
      "👀 the kettle's price: now $39.00, under your $40. That was its last wake.",
    );
    const stopped = { ...watch, outcome: "stopped" as const, text: "Enzo stopped watching x." };
    expect(noticeText(stopped)).toBe("👀 Enzo stopped watching x.");
    const live = eventText({
      kind: "watch",
      watch: 3,
      outcome: "reported",
      words: "the kettle's price: now $39.00.",
      chat_id: "w1",
      conversation_id: "c1",
      stopped: true,
    });
    expect(live).toBe("👀 the kettle's price: now $39.00.");
    expect(scheduledItem(live ?? "").text).toBe(live); // never a clock on top
  });

  it("shows a wake's message as the watch's, not as the user typing", () => {
    const messages: StoredMessage[] = [
      {
        role: "user",
        origin: "watch",
        parts: [
          { type: "text", text: "Tell me the new price." },
          { type: "text", text: "[sent …] Watch #3 saw a change" },
        ],
      },
      { role: "assistant", parts: [{ type: "text", text: "It is $39.00 now." }] },
    ];
    const items = toItems(messages, null, [watch]);
    expect(items.map((i) => [i.role, i.text])).toEqual([
      ["notice", "👀 Watch: Tell me the new price."],
      ["assistant", "It is $39.00 now."],
      ["notice", "👀 the kettle's price: now $39.00, under your $40. That was its last wake."],
    ]);
  });
});

describe("a request picked up after a sign-in (ADR 0088)", () => {
  it("shows one line where the message ran again, not the user typing it twice", () => {
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "Check my unread mail" }] },
      { role: "assistant", parts: [{ type: "text", text: "Connect Gmail first: /login google" }] },
      {
        role: "user",
        origin: "signin",
        parts: [
          { type: "text", text: "Check my unread mail" },
          { type: "text", text: "[sent …]" },
        ],
      },
      { role: "assistant", parts: [{ type: "text", text: "You have 3 unread." }] },
    ];
    expect(toItems(messages, null).map((i) => [i.role, i.text])).toEqual([
      ["user", "Check my unread mail"],
      ["assistant", "Connect Gmail first: /login google"],
      ["notice", "Signed in. Carrying on with your request"],
      ["assistant", "You have 3 unread."],
    ]);
  });
});

describe("the daily brief in a chat (ADR 0053)", () => {
  const text = "Fri 4 Dec: 2 events, 1 unread email.\n\nCalendar today\n- 09:00–09:30 Standup";
  const brief: ScheduledNotice = { ...base, kind: "brief", task: null, text, after: 1 };

  it("shows a line, then the whole brief as a reply, where it arrived", () => {
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "brief me at 7:30" }] },
      { role: "assistant", parts: [{ type: "text", text: "Done." }] },
    ];
    const items = toItems(messages, null, [brief]);
    expect(items.map((i) => [i.role, i.text, i.by])).toEqual([
      ["user", "brief me at 7:30", undefined],
      ["notice", "🌅 Daily brief", undefined],
      ["assistant", text, "daily brief"],
      ["assistant", "Done.", undefined],
    ]);
    const late = toItems([], null, [{ ...brief, late: true, due: "Fri 07:30" }]);
    expect(late[0]?.text).toBe("🌅 Daily brief (late: due Fri 07:30, Enzo wasn't running)");
  });

  it("is one line in the feed and in a live notice", () => {
    expect(noticeText(brief)).toBe("🌅 Daily brief: Fri 4 Dec: 2 events, 1 unread email.");
    const live = eventText({
      kind: "brief",
      brief: 7,
      run: 3,
      outcome: "reported",
      words: "Fri 4 Dec: 2 events.",
      text,
      late: false,
      due: "Fri 07:30",
      conversation_id: "c1",
    });
    expect(live).toBe("🌅 Daily brief: Fri 4 Dec: 2 events.");
  });

  it("arrives whole in the chat on screen while a reply streams", () => {
    const open = { ...initialState, status: "streaming" as const, conversationId: "c1" };
    const next = reduce(open, { type: "brief", text, late: false, due: "Fri 07:30" });
    expect(next.items.map((i) => [i.role, i.text])).toEqual([
      ["notice", "🌅 Daily brief"],
      ["assistant", text],
    ]);
  });
});
