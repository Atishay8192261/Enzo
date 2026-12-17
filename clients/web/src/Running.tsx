import { NOTHING_RUNNING, type RunningClient, type RunningLine, runningNow } from "@enzo/chat";
import { useCallback, useEffect, useState } from "react";

/**
 * Running now (R2-06): the helpers and workflow runs at work and the next scheduled items in one
 * list, each with Stop or Cancel. It reads the lists the terminal's /helpers, /runs and
 * /scheduled read. Cancelling a scheduled item asks first, as /cancel does.
 */
export function RunningNow({ client }: { client: RunningClient }) {
  const [lines, setLines] = useState<RunningLine[] | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [helpers, runs, scheduled] = await Promise.all([
      client.helpers(),
      client.workflowRuns(30),
      client.scheduled(),
    ]);
    setLines(runningNow({ helpers, runs, scheduled }));
  }, [client]);

  useEffect(() => {
    let live = true;
    load().catch((e: unknown) => {
      if (live) setError(`Couldn't load what is running: ${e instanceof Error ? e.message : e}`);
    });
    return () => {
      live = false;
    };
  }, [load]);

  const act = async (line: RunningLine) => {
    setAsking(null);
    try {
      if (line.kind === "helper") await client.stopHelper(line.id);
      else if (line.kind === "run") await client.stopWorkflowRun(line.id);
      else await client.cancelScheduled(line.id);
      setError(null);
      await load();
    } catch (e: unknown) {
      setError(`Couldn't ${line.action.toLowerCase()} it: ${e instanceof Error ? e.message : e}`);
    }
  };

  return (
    <div className="running">
      <h2>Running now</h2>
      {error && <p role="alert">{error}</p>}
      {lines === null && !error && <p className="muted">Loading…</p>}
      {lines?.length === 0 && <p className="muted">{NOTHING_RUNNING}</p>}
      <ul className="running-list">
        {lines?.map((line) => (
          <li key={line.key} className="running-line">
            <strong className="running-title">{line.title}</strong>
            <small className="running-detail">{line.detail}</small>
            {asking === line.key ? (
              <>
                <button type="button" className="ghost" onClick={() => setAsking(null)}>
                  No, keep it
                </button>
                <button type="button" onClick={() => act(line)}>
                  Yes, cancel “{line.title}”
                </button>
              </>
            ) : (
              <button
                type="button"
                className="ghost"
                aria-label={`${line.action} ${line.title}`}
                onClick={() => (line.kind === "scheduled" ? setAsking(line.key) : act(line))}
              >
                {line.action}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
