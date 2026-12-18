import type { Scheduled, ScheduledNotice } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { pastRuns, ScheduledTasks, when } from "./ScheduledTasks.tsx";

afterEach(cleanup);

const task: Scheduled = {
  id: 7,
  kind: "task",
  text: "Check the price of the blue kettle",
  next_at: "2026-12-19T17:00:00Z",
  next: "Fri 19 Dec 09:00",
  schedule: "every weekday at 09:00",
  timezone: "America/Los_Angeles",
  repeat: "weekdays",
  ends_on: null,
  runs: 2,
  stop_when: "it is under $40",
  conversation_id: "c-main",
  chat_id: "c-task",
};
const reminder: Scheduled = {
  ...task,
  id: 8,
  kind: "reminder",
  text: "Call the dentist",
  schedule: "once on Mon 22 Dec at 10:00",
  repeat: "once",
  runs: 0,
  stop_when: null,
  chat_id: null,
};
const run = (over: Partial<ScheduledNotice>): ScheduledNotice => ({
  kind: "task",
  task: task.text,
  text: "Still $52 at the shop.",
  due_at: "2026-12-17T17:00:00Z",
  delivered_at: "2026-12-17T17:00:05Z",
  late: false,
  after: 3,
  outcome: "reported",
  due: "Wed 09:00",
  chat_id: "c-task",
  ...over,
});

function client(items: Scheduled[], notices: ScheduledNotice[] = []) {
  const set = (id: number, status: "active" | "paused") => {
    const found = items.find((i) => i.id === id);
    if (!found) throw new Error("There is no reminder or task to change.");
    found.status = status;
    return found;
  };
  return {
    scheduled: vi.fn(async () => items.map((i) => ({ ...i }))),
    cancelScheduled: vi.fn(async () => {}),
    pauseScheduled: vi.fn(async (id: number) => set(id, "paused")),
    resumeScheduled: vi.fn(async (id: number) => set(id, "active")),
    conversationScheduled: vi.fn(async () => notices),
  };
}

describe("Scheduled tasks", () => {
  it("lists what is scheduled, opens one with its past runs, and opens its chat", async () => {
    const notices = [
      run({}),
      run({ due_at: "2026-12-18T17:00:00Z", outcome: "quiet", text: "No change." }),
      run({ task: "Something else" }),
      run({ kind: "reminder", task: null, text: "Call the dentist", outcome: "delivered" }),
    ];
    const c = client([task, reminder], notices);
    const onOpenChat = vi.fn();
    render(<ScheduledTasks client={c} onOpenChat={onOpenChat} />);
    expect(await screen.findByText("2 scheduled")).toBeTruthy();
    expect(
      screen.getByText("Reminder · once on Mon 22 Dec at 10:00 · next Fri 19 Dec 09:00"),
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^Check the price of the blue kettle/ }));
    const page = screen.getByRole("region", { name: task.text });
    expect(within(page).getByText("every weekday at 09:00")).toBeTruthy();
    expect(within(page).getByText("it is under $40")).toBeTruthy();
    const runs = await within(page).findByRole("list", { name: "Previous runs" });
    const items = within(runs).getAllByRole("listitem");
    // Only this task's runs, newest first.
    expect(items).toHaveLength(2);
    expect(within(items[0] as HTMLElement).getByText("Nothing new")).toBeTruthy();
    expect(within(items[1] as HTMLElement).getByText("Reported")).toBeTruthy();
    expect(c.conversationScheduled).toHaveBeenCalledWith("c-main");

    fireEvent.click(within(page).getByRole("button", { name: "Open its chat" }));
    expect(onOpenChat).toHaveBeenCalledWith("c-task");

    fireEvent.click(within(page).getByRole("button", { name: "All scheduled tasks" }));
    expect(screen.getByRole("region", { name: "Scheduled tasks" })).toBeTruthy();
  });

  it("asks before cancelling, and No keeps it", async () => {
    const c = client([task, reminder]);
    render(<ScheduledTasks client={c} onOpenChat={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel Call the dentist" }));
    fireEvent.click(screen.getByRole("button", { name: "No, keep it" }));
    expect(c.cancelScheduled).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Cancel Call the dentist" }));
    c.scheduled.mockResolvedValueOnce([task]);
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    await waitFor(() => expect(c.cancelScheduled).toHaveBeenCalledWith(8));
    expect(await screen.findByText("1 scheduled")).toBeTruthy();
  });

  it("pauses and resumes without asking, and says so in the list", async () => {
    const c = client([{ ...task }, { ...reminder }]);
    render(<ScheduledTasks client={c} onOpenChat={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /^Check the price of the blue kettle/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(c.pauseScheduled).toHaveBeenCalledWith(7));
    expect(await screen.findByText("Paused: it runs nothing until you resume it")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "All scheduled tasks" }));
    const row = (await screen.findByText("Task · every weekday at 09:00 · paused")).closest("li");
    expect(row?.className).toBe("sched-item paused");

    fireEvent.click(screen.getByRole("button", { name: /^Check the price of the blue kettle/ }));
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(c.resumeScheduled).toHaveBeenCalledWith(7));
    expect(await screen.findByText("Fri 19 Dec 09:00")).toBeTruthy();
    expect(c.cancelScheduled).not.toHaveBeenCalled();
  });

  it("says why when a pause fails", async () => {
    const c = client([{ ...task }]);
    c.pauseScheduled.mockRejectedValueOnce(new Error("HTTP 404: already done"));
    render(<ScheduledTasks client={c} onOpenChat={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /^Check the price of the blue kettle/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't pause “Check the price of the blue kettle”: HTTP 404: already done",
    );
  });

  it("says when nothing is scheduled, and when one hasn't run yet", async () => {
    render(<ScheduledTasks client={client([])} onOpenChat={vi.fn()} />);
    expect(await screen.findByText(/Nothing is scheduled/)).toBeTruthy();
    cleanup();
    render(<ScheduledTasks client={client([reminder])} onOpenChat={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: /^Call the dentist/ }));
    expect(await screen.findByText("It hasn't run yet.")).toBeTruthy();
  });

  it("matches a brief's runs by kind, since each brief's words differ", () => {
    const brief: Scheduled = { ...task, kind: "brief", text: "Daily brief" };
    const got = pastRuns(brief, [
      run({ kind: "brief", task: null, text: "Fri: 3 events" }),
      run({}),
    ]);
    expect(got).toHaveLength(1);
  });
});

describe("a run's time", () => {
  it("reads in the item's own zone, as its schedule does", () => {
    expect(when("2026-12-18T17:00:00Z", "America/Los_Angeles")).toBe("Fri 18 Dec, 09:00");
    expect(when("2026-12-18T17:00:00Z", "Not/AZone")).toMatch(/Dec/);
  });
});
