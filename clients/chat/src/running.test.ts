import type { Helper, Scheduled, WorkflowRun } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import { NOTHING_RUNNING, runningNow, runningSince } from "./running.ts";

const NOW = Date.parse("2026-12-17T12:00:00Z");
const ago = (s: number) => new Date(NOW - s * 1000).toISOString();

const helper = (over: Partial<Helper>): Helper =>
  ({
    id: 1,
    title: "Compare laptops",
    status: "working",
    created_at: ago(5 * 60),
    finished_at: null,
    waiting: null,
    ...over,
  }) as Helper;
const run = (over: Partial<WorkflowRun>): WorkflowRun =>
  ({
    id: 7,
    title: "Compare kettles",
    status: "running",
    created_at: ago(90),
    finished_at: null,
    steps: 4,
    steps_done: 1,
    ...over,
  }) as WorkflowRun;
const due = (id: number, over: Partial<Scheduled> = {}): Scheduled =>
  ({ id, kind: "reminder", text: `Reminder ${id}`, next: "Sat 09:00", ...over }) as Scheduled;

describe("how long something has run", () => {
  it("says seconds, minutes, hours and days in plain words", () => {
    expect(runningSince(ago(20), NOW)).toBe("for under a minute");
    expect(runningSince(ago(60), NOW)).toBe("for 1 minute");
    expect(runningSince(ago(5 * 60), NOW)).toBe("for 5 minutes");
    expect(runningSince(ago(3600), NOW)).toBe("for 1 hour");
    expect(runningSince(ago(3 * 3600), NOW)).toBe("for 3 hours");
    expect(runningSince(ago(2 * 86400), NOW)).toBe("for 2 days");
  });
});

describe("the one view of what runs now", () => {
  it("lists helpers, then runs, then scheduled items, each with its action", () => {
    const lines = runningNow({ helpers: [helper({})], runs: [run({})], scheduled: [due(3)] }, NOW);
    expect(lines).toEqual([
      {
        key: "helper-1",
        kind: "helper",
        id: 1,
        title: "Compare laptops",
        detail: "helper · for 5 minutes",
        action: "Stop",
        needsYou: false,
      },
      {
        key: "run-7",
        kind: "run",
        id: 7,
        title: "Compare kettles",
        detail: "workflow · 1 of 4 steps done · for 1 minute",
        action: "Stop",
        needsYou: false,
      },
      {
        key: "scheduled-3",
        kind: "scheduled",
        id: 3,
        title: "Reminder 3",
        detail: "reminder · due Sat 09:00",
        action: "Cancel",
        needsYou: false,
      },
    ]);
  });

  it("keeps only helpers and runs at work, and says when one waits for the user", () => {
    const lines = runningNow(
      {
        helpers: [
          helper({ id: 1, status: "done" }),
          helper({ id: 2, status: "waiting", waiting: "Send an email" }),
          helper({ id: 3, status: "failed" }),
        ],
        runs: [
          run({ id: 8, status: "failed" }),
          run({ id: 9, status: "waiting" }),
          run({ id: 10, status: "stopped" }),
        ],
        scheduled: [],
      },
      NOW,
    );
    expect(lines.map((l) => l.key)).toEqual(["helper-2", "run-9"]);
    expect(lines[0]).toMatchObject({ needsYou: true, detail: "helper · needs you: Send an email" });
    expect(lines[1]?.needsYou).toBe(true);
  });

  it("shows at most 5 scheduled items, and words a task and a missing time", () => {
    const lines = runningNow(
      {
        helpers: [],
        runs: [],
        scheduled: [1, 2, 3, 4, 5, 6, 7].map((i) =>
          due(i, i === 1 ? { kind: "task", next: null } : {}),
        ),
      },
      NOW,
    );
    expect(lines.map((l) => l.id)).toEqual([1, 2, 3, 4, 5]);
    expect(lines[0]?.detail).toBe("task · due soon");
  });

  it("says a paused one is paused, not when it is due", () => {
    const lines = runningNow(
      { helpers: [], runs: [], scheduled: [due(1, { status: "paused" })] },
      NOW,
    );
    expect(lines[0]?.detail).toBe("reminder · paused");
  });

  it("has nothing to show when nothing runs", () => {
    expect(runningNow({ helpers: [], runs: [], scheduled: [] }, NOW)).toEqual([]);
    expect(NOTHING_RUNNING).toBe("Nothing is running.");
  });
});
