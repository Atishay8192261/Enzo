import type { FeedItem, QuietHours } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import {
  feedPlace,
  feedText,
  phoneWords,
  QUIET_KINDS,
  quietCommand,
  quietWords,
  unreadWords,
} from "./feed.ts";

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

describe("phone pings (ADR 0083)", () => {
  it("says how to subscribe while on, and how to turn them on while off", () => {
    const off = phoneWords({ on: false, server: "https://ntfy.sh", topic: null, subscribe: null });
    expect(off).toContain("Phone pings are off. /phone on");
    const on = phoneWords({
      on: true,
      server: "https://ntfy.sh",
      topic: "t0p1c",
      subscribe: "https://ntfy.sh/t0p1c",
    });
    expect(on.split("\n")).toEqual([
      "Phone pings are on, through https://ntfy.sh.",
      "On your phone: install the ntfy app and subscribe to this topic (keep it secret: anyone with it can read the pings): t0p1c",
      "Or open https://ntfy.sh/t0p1c",
      "A ping says only “Enzo has a reminder”, “An approval is waiting” or “Enzo has an update”: open Enzo to see what. /phone test sends one now; /phone off stops them.",
    ]);
  });
});

const NONE: QuietHours = { start: null, end: null, days: [], feed_only: [], held: 0 };

describe("quiet hours, quiet days and Feed-only kinds in words (ADR 0071, 0095)", () => {
  it("says what is quiet, in the same words on every surface", () => {
    expect(quietWords(NONE)).toBe("No quiet hours: Enzo's reports notify at any time.");
    const night = { ...NONE, start: "22:00", end: "07:30", held: 2 };
    expect(quietWords(night)).toBe(
      "Quiet 22:00-07:30: Enzo's reports go to the Feed without a notification, then one note when it ends. Reminders still notify. 2 waiting for the morning.",
    );
    expect(quietWords({ ...NONE, days: ["sat", "sun"] })).toMatch(
      /^Quiet on sat, sun: Enzo's reports go to the Feed without a notification/,
    );
    expect(quietWords({ ...night, held: 0, days: ["sat", "sun"] })).toMatch(
      /^Quiet 22:00-07:30 and on sat, sun: /,
    );
    const feedOnly = quietWords({ ...NONE, feed_only: ["watch", "brief"] });
    expect(feedOnly).toMatch(/^No quiet hours/);
    expect(feedOnly).toContain("Feed only (never a notification, any hour): watch, brief.");
    expect(QUIET_KINDS.map((k) => k.name)).toEqual([
      "brief",
      "watch",
      "email",
      "helper",
      "workflow",
      "task",
    ]);
  });
});

function quietClient(state: Partial<QuietHours> = {}) {
  const now: QuietHours = { ...NONE, ...state };
  return {
    now,
    quiet: async () => now,
    setQuiet: async (start: string, end: string) => Object.assign(now, { start, end }),
    setQuietDays: async (days: string[]) => Object.assign(now, { days }),
    setQuietFeedOnly: async (kinds: string[]) => Object.assign(now, { feed_only: kinds }),
    quietOff: async () => Object.assign(now, NONE),
  };
}

describe("/quiet, for every surface that types it (ADR 0095)", () => {
  it("sets days, weekends and no days", async () => {
    const c = quietClient();
    expect((await quietCommand(c, "days sat,sun")).text).toMatch(/^Quiet on sat, sun/);
    expect(c.now.days).toEqual(["sat", "sun"]);
    await quietCommand(c, "days none");
    expect(c.now.days).toEqual([]);
    await quietCommand(c, "weekends");
    expect(c.now.days).toEqual(["sat", "sun"]);
    await quietCommand(c, "days mon fri"); // spaces work as well as commas
    expect(c.now.days).toEqual(["mon", "fri"]);
  });

  it("makes a kind Feed only and back, keeping the others", async () => {
    const c = quietClient({ feed_only: ["brief"] });
    expect((await quietCommand(c, "feed-only watch")).text).toContain("Feed only");
    expect(c.now.feed_only).toEqual(["brief", "watch"]);
    await quietCommand(c, "notify brief");
    expect(c.now.feed_only).toEqual(["watch"]);
  });

  it("shows all, sets a window, and turns everything off", async () => {
    const c = quietClient({ days: ["sat"], feed_only: ["task"] });
    const shown = (await quietCommand(c, "")).text;
    expect(shown).toContain("Quiet on sat");
    expect(shown).toContain("Feed only (never a notification, any hour): task.");
    expect((await quietCommand(c, "22:00-7:30")).text).toMatch(/^Quiet 22:00-7:30 and on sat/);
    const off = await quietCommand(c, "off");
    expect(off.text).toMatch(/^Quiet hours are off/);
    expect(c.now).toEqual(NONE);
  });

  it("says what it expected, never sends a stranger, and passes on the gateway's reason", async () => {
    const c = quietClient();
    for (const bad of [
      "soon",
      "feed-only",
      "notify",
      "feed-only news",
      "notify reminder",
      "days",
    ]) {
      const reply = await quietCommand(c, bad);
      expect(reply.error).toBe(true);
    }
    expect((await quietCommand(c, "feed-only news")).text).toBe(
      "“news” is not a kind of report: use brief, watch, email, helper, workflow or task.",
    );
    expect((await quietCommand(c, "soon")).text).toContain("Usage: /quiet 22:00-07:30");
    const refused = {
      ...c,
      setQuietDays: async () => {
        throw new Error(
          "HTTP 422: “someday” is not a day of the week: use mon, tue, wed, thu, fri, sat or sun.",
        );
      },
    };
    expect(await quietCommand(refused, "days someday")).toEqual({
      text: "“someday” is not a day of the week: use mon, tue, wed, thu, fri, sat or sun.",
      error: true,
    });
    expect(c.now).toEqual(NONE);
  });
});
