import { describe, expect, it, mock } from "bun:test";
import { quietRange } from "@enzo/chat";
import { GatewayError } from "@enzo/sdk";
import { enter, fakeClient, screen, until } from "./testing.tsx";

describe("quiet hours (ADR 0071)", () => {
  it("reads a range of 24-hour times, with or without minutes", () => {
    expect(quietRange("22:00-07:30")).toEqual(["22:00", "07:30"]);
    expect(quietRange(" 22 - 7:30 ")).toEqual(["22:00", "7:30"]);
    expect(quietRange("10pm-7am")).toBeNull();
    expect(quietRange("22:00")).toBeNull();
  });

  it("/quiet sets, shows and turns off the window", async () => {
    const none = { days: [], feed_only: [], held: 0 };
    const setQuiet = mock(async (start: string, end: string) => ({ ...none, start, end }));
    const quietOff = mock(async () => ({ ...none, start: null, end: null }));
    const client = fakeClient({
      setQuiet,
      quietOff,
      quiet: async () => ({ ...none, start: "22:00", end: "07:30", held: 3 }),
    });
    await using s = await screen(client, { width: 120, height: 40 });
    await enter(s, "/quiet 22:00-7:30");
    await until(s, "Quiet 22:00-7:30");
    expect(setQuiet).toHaveBeenCalledWith("22:00", "7:30");
    await enter(s, "/quiet 23 - 6:15"); // spaces around the dash, as people type it
    await until(s, "Quiet 23:00-6:15");
    expect(setQuiet).toHaveBeenLastCalledWith("23:00", "6:15");
    await enter(s, "/quiet");
    await until(s, "3 waiting for the");
    await enter(s, "/quiet off");
    await until(s, "Quiet hours are off");
    expect(quietOff).toHaveBeenCalled();
    await enter(s, "/quiet soon");
    await until(s, "Usage: /quiet 22:00-07:30");
  });

  it("/quiet sets quiet days and Feed-only kinds (ADR 0095)", async () => {
    const none = { start: null, end: null, held: 0 };
    const setQuietDays = mock(async (days: string[]) => ({ ...none, days, feed_only: [] }));
    const setQuietFeedOnly = mock(async (kinds: string[]) => ({
      ...none,
      days: [],
      feed_only: kinds,
    }));
    const client = fakeClient({
      setQuietDays,
      setQuietFeedOnly,
      quiet: async () => ({ ...none, days: ["sat"], feed_only: ["brief"] }),
    });
    await using s = await screen(client, { width: 140, height: 40 });
    await enter(s, "/quiet days sat,sun");
    await until(s, "Quiet on sat, sun");
    expect(setQuietDays).toHaveBeenLastCalledWith(["sat", "sun"]);
    await enter(s, "/quiet weekends");
    await until(s, "Quiet on sat, sun");
    expect(setQuietDays).toHaveBeenCalledTimes(2);
    await enter(s, "/quiet days none");
    expect(setQuietDays).toHaveBeenLastCalledWith([]);
    await enter(s, "/quiet feed-only watch");
    await until(s, "Feed only (never a notification, any hour): brief, watch.");
    expect(setQuietFeedOnly).toHaveBeenLastCalledWith(["brief", "watch"]);
    await enter(s, "/quiet notify brief");
    expect(setQuietFeedOnly).toHaveBeenLastCalledWith([]);
    await enter(s, "/quiet feed-only news");
    await until(s, "is not a kind of report");
  });

  it("says why the gateway refused a window", async () => {
    const client = fakeClient({
      setQuiet: async () => {
        throw new GatewayError("HTTP 422: Quiet hours need a start and an end that differ.", 422);
      },
    });
    await using s = await screen(client, { width: 120 });
    await enter(s, "/quiet 22:00-22:00");
    await until(s, "need a start and an end that differ");
  });
});
