import type { GatewayClient, Helper, Scheduled, WorkflowRun } from "@enzo/sdk";

/** What "Running now" reads, from the helpers, workflow runs and scheduled items that exist (R2-06). */
export type RunningClient = Pick<
  GatewayClient,
  "helpers" | "workflowRuns" | "scheduled" | "stopHelper" | "stopWorkflowRun" | "cancelScheduled"
>;

export const NOTHING_RUNNING = "Nothing is running.";
/** How many scheduled items "Running now" shows: the next few. */
export const SCHEDULED_SHOWN = 5;

export interface RunningLine {
  key: string;
  kind: "helper" | "run" | "scheduled";
  /** The helper, run or scheduled item's own number. */
  id: number;
  title: string;
  /** What it is and how long it has run or when it is due: "helper · for 5 minutes". */
  detail: string;
  action: "Stop" | "Cancel";
  /** It waits for the user's approval. */
  needsYou: boolean;
}

const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? "" : "s"}`;

/** How long ago it started: "for 5 minutes". */
export function runningSince(iso: string, now = Date.now()): string {
  const s = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (s < 60) return "for under a minute";
  if (s < 3600) return `for ${plural(Math.floor(s / 60), "minute")}`;
  if (s < 86400) return `for ${plural(Math.floor(s / 3600), "hour")}`;
  return `for ${plural(Math.floor(s / 86400), "day")}`;
}

const atWork = (s: string) => s === "working" || s === "running" || s === "waiting";

/** Helpers at work, then runs at work, then the next few scheduled items, as one list. */
export function runningNow(
  all: { helpers: Helper[]; runs: WorkflowRun[]; scheduled: Scheduled[] },
  now = Date.now(),
): RunningLine[] {
  const helpers = all.helpers
    .filter((h) => atWork(h.status))
    .map((h): RunningLine => {
      const needsYou = h.status === "waiting";
      return {
        key: `helper-${h.id}`,
        kind: "helper",
        id: h.id,
        title: h.title,
        detail: needsYou
          ? `helper · needs you${h.waiting ? `: ${h.waiting}` : ""}`
          : `helper · ${runningSince(h.created_at, now)}`,
        action: "Stop",
        needsYou,
      };
    });
  const runs = all.runs
    .filter((r) => atWork(r.status))
    .map(
      (r): RunningLine => ({
        key: `run-${r.id}`,
        kind: "run",
        id: r.id,
        title: r.title,
        detail: `workflow · ${r.steps_done} of ${r.steps} steps done · ${runningSince(r.created_at, now)}`,
        action: "Stop",
        needsYou: r.status === "waiting",
      }),
    );
  const scheduled = all.scheduled.slice(0, SCHEDULED_SHOWN).map(
    (s): RunningLine => ({
      key: `scheduled-${s.id}`,
      kind: "scheduled",
      id: s.id,
      title: s.text,
      detail: `${s.kind} · ${s.status === "paused" ? "paused" : `due ${s.next ?? "soon"}`}`,
      action: "Cancel",
      needsYou: false,
    }),
  );
  return [...helpers, ...runs, ...scheduled];
}
