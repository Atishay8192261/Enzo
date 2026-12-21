import { describe, expect, it, mock } from "bun:test";
import type { Scheduled } from "@enzo/sdk";
import { act } from "react";
import { enter, fakeClient, gone, helperOf, press, runOf, screen, until } from "./testing.tsx";

const MOM: Scheduled = {
  id: 3,
  kind: "reminder",
  text: "Call mom",
  next_at: "2026-12-21T17:00:00Z",
  next: "Mon 21 Dec 09:00",
  schedule: "once, Mon 21 Dec 2026 at 09:00",
  timezone: "America/Los_Angeles",
  repeat: "once",
  ends_on: null,
  runs: 0,
  stop_when: null,
  conversation_id: "c1",
  chat_id: null,
};

const down = (s: Awaited<ReturnType<typeof screen>>) =>
  act(async () => {
    s.mockInput.pressArrow("down");
  });

describe("/running: what Enzo is doing now (R2-06)", () => {
  it("lists helpers, workflow runs and the next scheduled items, finished ones left out", async () => {
    const client = fakeClient({
      helpers: async () => [helperOf(3), helperOf(2, { status: "done" })],
      workflowRuns: async () => [runOf(7), runOf(6, { status: "done" })],
      scheduled: async () => [MOM],
    });
    await using s = await screen(client);
    await enter(s, "/running");
    const list = await until(s, "Running now");
    expect(list).toContain("#3 Compare 5 laptops");
    expect(list).toContain("helper ·");
    expect(list).toContain("#7 Compare products");
    expect(list).toContain("workflow · 1 of 3 steps done");
    expect(list).toContain("Call mom");
    expect(list).toContain("reminder · due Mon 21 Dec 09:00");
    expect(list).not.toContain("#2");
    expect(list).not.toContain("#6");
  });

  it("says when nothing is running", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/running");
    await until(s, "Nothing is running.");
  });

  it("stops the helper picked, and the run picked", async () => {
    const stopHelper = mock(async (id: number) => ({
      stopped: true,
      helper: helperOf(id, { status: "stopped" }),
    }));
    const stopWorkflowRun = mock(async (id: number) => ({
      stopped: true,
      run: runOf(id, { status: "stopped" }),
    }));
    const client = fakeClient({
      helpers: async () => [helperOf(3)],
      workflowRuns: async () => [runOf(7)],
      stopHelper,
      stopWorkflowRun,
    });
    await using s = await screen(client);
    await enter(s, "/running");
    await until(s, "Running now");
    await press(s, "RETURN");
    await until(s, "Stopped helper #3 “Compare 5 laptops”.");
    expect(stopHelper).toHaveBeenCalledWith(3);
    await enter(s, "/running");
    await until(s, "Running now");
    await down(s);
    await press(s, "RETURN");
    await until(s, "Stopped workflow run #7");
    expect(stopWorkflowRun).toHaveBeenCalledWith(7);
  });

  it("asks before cancelling a scheduled item, as /cancel does", async () => {
    const cancelScheduled = mock(async (_id: number) => {});
    await using s = await screen(fakeClient({ scheduled: async () => [MOM], cancelScheduled }));
    await enter(s, "/running");
    await until(s, "Running now");
    await press(s, "RETURN");
    await until(s, "Cancel this?");
    await press(s, "RETURN"); // keep it
    await gone(s, "Cancel this?");
    expect(cancelScheduled).not.toHaveBeenCalled();
    await enter(s, "/running");
    await until(s, "Running now");
    await press(s, "RETURN");
    await until(s, "Yes, cancel “Call mom”");
    await down(s);
    await press(s, "RETURN");
    await until(s, "Cancelled “Call mom”.");
    expect(cancelScheduled).toHaveBeenCalledWith(3);
  });
});
