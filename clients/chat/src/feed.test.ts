import type { FeedItem } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import { feedPlace, feedText, unreadWords } from "./feed.ts";

const reminder: FeedItem = {
  kind: "reminder",
  outcome: "delivered",
  task: null,
  text: "Call mom",
  late: false,
  due: "Fri 09:00",
  at: "2026-12-04T17:00:00Z",
  conversation_id: "c1",
  chat_title: "Groceries",
  chat_id: null,
  needs_you: false,
  new: true,
};

describe("the feed (spec §10.1)", () => {
  it("words each item as the chat it arrived in does", () => {
    expect(feedText(reminder)).toBe("Reminder: Call mom");
    expect(feedText({ ...reminder, late: true })).toBe(
      "Reminder: Call mom (late: due Fri 09:00, Enzo wasn't running)",
    );
    const task = { ...reminder, kind: "task", task: "Check fares to Lisbon" } as const;
    expect(feedText({ ...task, text: "Down to $412.", outcome: "reported" })).toBe(
      "Check fares to Lisbon: Down to $412.",
    );
    expect(feedText({ ...task, text: "", outcome: "needs_approval", needs_you: true })).toBe(
      "Check fares to Lisbon: it waits for your approval in its own chat.",
    );
    expect(feedText({ ...reminder, kind: "watch", text: "The price fell to $9." })).toBe(
      "👀 The price fell to $9.",
    );
    const brief = { ...reminder, kind: "brief", outcome: "reported" } as const;
    expect(feedText({ ...brief, text: "Fri 4 Dec: 2 events.\n\nCalendar today\n- …" })).toBe(
      "🌅 Daily brief: Fri 4 Dec: 2 events.",
    );
    const helper = { ...reminder, kind: "helper", outcome: "done" } as const;
    expect(feedText({ ...helper, text: "A helper finished: Research" })).toBe(
      "A helper finished: Research",
    );
  });

  it("says where it arrived, and how many are new", () => {
    expect(feedPlace(reminder)).toBe("in “Groceries”");
    expect(feedPlace({ ...reminder, chat_title: null })).toBe("in “Untitled chat”");
    expect(unreadWords(3)).toBe("3 new");
    expect(unreadWords(0)).toBeNull();
  });
});
