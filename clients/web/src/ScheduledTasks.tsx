import type { GatewayClient, RunOutcome, Scheduled, ScheduledNotice } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";
import { Icon } from "./Shell.tsx";

export type ScheduledTasksClient = Pick<
  GatewayClient,
  "scheduled" | "cancelScheduled" | "pauseScheduled" | "resumeScheduled" | "conversationScheduled"
>;

const paused = (item: Scheduled) => item.status === "paused";

const KIND: Record<Scheduled["kind"], string> = {
  reminder: "Reminder",
  task: "Task",
  brief: "Daily brief",
};

const OUTCOME: Record<RunOutcome, string> = {
  delivered: "Sent",
  reported: "Reported",
  quiet: "Nothing new",
  finished: "Done",
  needs_approval: "Waited for your yes",
  failed: "Failed",
  stopped: "Stopped",
};

/** When a run was due, in the item's own zone and the server's style ("Fri 19 Dec, 09:00"), so it
 * reads like the schedule above it. */
export function when(iso: string, timeZone: string): string {
  const opts: Intl.DateTimeFormatOptions = {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  };
  try {
    return new Date(iso).toLocaleString("en-GB", { ...opts, timeZone });
  } catch {
    return new Date(iso).toLocaleString("en-GB", opts); // an unknown zone: the device's own
  }
}

/** How many past runs the detail page shows, newest first. */
export const RUNS_SHOWN = 10;

/** A scheduled item's past runs, among the notices that arrived in its chat: newest first. */
export function pastRuns(item: Scheduled, notices: ScheduledNotice[]): ScheduledNotice[] {
  return notices
    .filter(
      (n) =>
        n.kind === item.kind &&
        (item.kind === "brief" ||
          (item.kind === "task" ? n.task === item.text : n.text === item.text)),
    )
    .sort((a, b) => b.due_at.localeCompare(a.due_at))
    .slice(0, RUNS_SHOWN);
}

/**
 * Settings > Scheduled tasks (the reference app's Scheduled Tasks): every reminder, task and daily brief still
 * to come, each opening a page with its schedule and past runs. Cancel asks first, as /cancel
 * does. Pause and Resume do not ask: either is undone with one press (ADR 0108).
 */
export function ScheduledTasks({
  client,
  onOpenChat,
}: {
  client: ScheduledTasksClient;
  /** Open a chat (a task's own chat, where its whole runs can be read). */
  onOpenChat: (id: string) => void;
}) {
  const [items, setItems] = useState<Scheduled[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [asking, setAsking] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setItems(await client.scheduled());
  }, [client]);

  useEffect(() => {
    let live = true;
    load().catch((e: unknown) => {
      if (live) setError(`Couldn't load what is scheduled: ${e instanceof Error ? e.message : e}`);
    });
    return () => {
      live = false;
    };
  }, [load]);

  const cancel = async (item: Scheduled) => {
    setAsking(null);
    try {
      await client.cancelScheduled(item.id);
      setError(null);
      setOpen(null);
      await load();
    } catch (e: unknown) {
      setError(`Couldn't cancel “${item.text}”: ${e instanceof Error ? e.message : e}`);
    }
  };

  const hold = async (item: Scheduled) => {
    const on = !paused(item);
    try {
      await (on ? client.pauseScheduled(item.id) : client.resumeScheduled(item.id));
      setError(null);
      await load();
    } catch (e: unknown) {
      const act = on ? "pause" : "resume";
      setError(`Couldn't ${act} “${item.text}”: ${e instanceof Error ? e.message : e}`);
    }
  };

  const shown = items?.find((i) => i.id === open);
  if (shown)
    return (
      <ScheduledDetail
        item={shown}
        client={client}
        error={error}
        asking={asking === shown.id}
        onAsk={(on) => setAsking(on ? shown.id : null)}
        onCancel={() => cancel(shown)}
        onHold={() => hold(shown)}
        onBack={() => {
          setAsking(null);
          setOpen(null);
        }}
        onOpenChat={onOpenChat}
      />
    );

  return (
    <section className="scheduled" aria-label="Scheduled tasks">
      {error && <p role="alert">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items && (
        <p className="muted">
          {items.length === 0
            ? "Nothing is scheduled. Ask Enzo to remind you of something, or to do a task every morning."
            : `${items.length} scheduled`}
        </p>
      )}
      {items && items.length > 0 && (
        <ul className="sched-list">
          {items.map((item) => (
            <li key={item.id} className={paused(item) ? "sched-item paused" : "sched-item"}>
              <button type="button" className="sched-open" onClick={() => setOpen(item.id)}>
                <strong>{item.text}</strong>
                <small>
                  {item.text === KIND[item.kind] ? "" : `${KIND[item.kind]} · `}
                  {item.schedule}
                  {paused(item) ? " · paused" : item.next ? ` · next ${item.next}` : ""}
                </small>
              </button>
              {asking === item.id ? (
                <span className="sched-ask">
                  <button type="button" className="ghost" onClick={() => setAsking(null)}>
                    No, keep it
                  </button>
                  <button type="button" onClick={() => cancel(item)}>
                    Yes, cancel it
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className="round ghost"
                  aria-label={`Cancel ${item.text}`}
                  title="Cancel"
                  onClick={() => setAsking(item.id)}
                >
                  <Icon name="trash" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ScheduledDetail({
  item,
  client,
  error,
  asking,
  onAsk,
  onCancel,
  onHold,
  onBack,
  onOpenChat,
}: {
  item: Scheduled;
  client: ScheduledTasksClient;
  error: string | null;
  asking: boolean;
  onAsk: (on: boolean) => void;
  onCancel: () => void;
  /** Pause it, or resume it when paused. */
  onHold: () => void;
  onBack: () => void;
  onOpenChat: (id: string) => void;
}) {
  const [runs, setRuns] = useState<ScheduledNotice[] | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const where = item.conversation_id;

  useEffect(() => {
    let live = true;
    if (where === null) {
      setRuns([]);
      return;
    }
    client
      .conversationScheduled(where)
      .then((all) => {
        if (live) setRuns(pastRuns(item, all));
      })
      .catch((e: unknown) => {
        if (live) setRunsError(`Couldn't load its runs: ${e instanceof Error ? e.message : e}`);
      });
    return () => {
      live = false;
    };
  }, [client, where, item]);

  const chat = item.chat_id ?? item.conversation_id;
  return (
    <section className="scheduled sched-detail" aria-label={item.text}>
      <button type="button" className="link" onClick={onBack}>
        All scheduled tasks
      </button>
      <h3>{item.text}</h3>
      {error && <p role="alert">{error}</p>}
      <dl className="sched-facts">
        <div>
          <dt>Kind</dt>
          <dd>{KIND[item.kind]}</dd>
        </div>
        <div>
          <dt>Schedule</dt>
          <dd>{item.schedule}</dd>
        </div>
        <div>
          <dt>Next</dt>
          <dd>
            {paused(item)
              ? "Paused: it runs nothing until you resume it"
              : (item.next ?? "Not set")}
          </dd>
        </div>
        {item.stop_when && (
          <div>
            <dt>Done when</dt>
            <dd>{item.stop_when}</dd>
          </div>
        )}
        <div>
          <dt>Runs so far</dt>
          <dd>{item.runs}</dd>
        </div>
      </dl>
      <div className="sched-actions">
        {chat && (
          <button type="button" onClick={() => onOpenChat(chat)}>
            Open its chat
          </button>
        )}
        <button type="button" className="ghost" onClick={onHold}>
          {paused(item) ? "Resume" : "Pause"}
        </button>
        {asking ? (
          <>
            <button type="button" className="ghost" onClick={() => onAsk(false)}>
              No, keep it
            </button>
            <button type="button" onClick={onCancel}>
              Yes, cancel “{item.text}”
            </button>
          </>
        ) : (
          <button type="button" className="ghost" onClick={() => onAsk(true)}>
            Cancel it
          </button>
        )}
      </div>
      <h4>Previous runs</h4>
      {runsError && <p role="alert">{runsError}</p>}
      {runs === null && !runsError && <p className="muted">Loading…</p>}
      {runs?.length === 0 && <p className="muted">It hasn't run yet.</p>}
      {runs && runs.length > 0 && (
        <ul className="sched-runs" aria-label="Previous runs">
          {runs.map((r) => (
            <li key={`${r.due_at}-${r.delivered_at}`} className="sched-run">
              <span className="sched-run-when">
                {when(r.due_at, item.timezone)}
                {r.late ? " (late)" : ""}
              </span>
              <span className={`sched-run-outcome ${r.outcome}`}>{OUTCOME[r.outcome]}</span>
              {item.kind === "task" && <p className="sched-run-text">{r.text}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
