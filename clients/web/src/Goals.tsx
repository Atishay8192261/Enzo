import type { FilesClient, GoalsClient } from "@enzo/chat";
import type { Goal } from "@enzo/sdk";
import { useEffect, useState } from "react";
import { Files } from "./Files.tsx";

const STATUS: Record<Goal["status"], string> = { open: "Open", done: "Done", dropped: "Given up" };

/**
 * The Goals view (spec §10.2): what the user is working toward, each goal with its status, its
 * steps and the evidence for each one (spec §6.5), its check-ins, and the documents in its folder.
 */
export function Goals({ client }: { client: GoalsClient & FilesClient }) {
  const [which, setWhich] = useState<"open" | "closed">("open");
  const [goals, setGoals] = useState<Goal[] | null>(null);
  const [file, setFile] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setGoals(null);
    client
      .goals(which)
      .then((list) => {
        if (!live) return;
        setGoals(list.goals);
        setFile(list.file);
        setError(null);
      })
      .catch((e: unknown) => {
        if (live) setError(`Couldn't load your goals: ${e instanceof Error ? e.message : e}`);
      });
    return () => {
      live = false;
    };
  }, [client, which]);

  return (
    <div className="goals">
      <h2>Goals</h2>
      <div className="tabs" role="tablist" aria-label="Which goals">
        <button
          type="button"
          role="tab"
          aria-selected={which === "open"}
          onClick={() => setWhich("open")}
        >
          Open
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={which === "closed"}
          onClick={() => setWhich("closed")}
        >
          Finished
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {goals === null && !error && <p className="muted">Loading…</p>}
      {goals?.length === 0 && (
        <p className="muted">
          {which === "open"
            ? "No open goals. Tell Enzo what you're working toward, like “renew my passport by March”."
            : "No finished goals yet."}
        </p>
      )}
      <ul className="goal-list">
        {goals?.map((g) => (
          <li key={g.id} className="goal">
            <div className="goal-head">
              <h3>{g.title}</h3>
              <span className={`pill ${g.status}`}>{STATUS[g.status]}</span>
            </div>
            <small className="muted">
              {[g.due && `Due ${g.due}`, g.folder, g.chat && `Set in “${g.chat}”`]
                .filter(Boolean)
                .join(" · ")}
            </small>
            {g.steps.length > 0 && (
              <ol className="steps" aria-label="Steps">
                {g.steps.map((s) => (
                  <li key={s.number} className={s.done ? "done" : ""}>
                    <span className="tick" aria-hidden="true">
                      {s.done ? "✓" : "○"}
                    </span>
                    <span>
                      {s.text}
                      {s.evidence && (
                        <small className="evidence">
                          {s.evidence.evidence ? `${s.evidence.evidence} · ` : ""}
                          {s.evidence.said}
                        </small>
                      )}
                    </span>
                  </li>
                ))}
              </ol>
            )}
            {g.check_ins.length > 0 && (
              <ul className="check-ins" aria-label="Check-ins">
                {g.check_ins.map((c) => (
                  <li key={c.id}>
                    {c.text} · {c.schedule}
                    {c.next ? ` · next ${c.next}` : ""}
                  </li>
                ))}
              </ul>
            )}
            {g.closing && (
              <p className="closing">
                {g.status === "done" ? "Done: " : "Given up: "}
                {g.closing.evidence ? `${g.closing.evidence} · ` : ""}
                {g.closing.said}
              </p>
            )}
            {g.documents && g.documents.length > 0 && <Files files={g.documents} client={client} />}
          </li>
        ))}
      </ul>
      {file && <p className="muted small">A read-only copy is kept in {file}.</p>}
    </div>
  );
}
