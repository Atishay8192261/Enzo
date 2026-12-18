import {
  type ApprovalsClient,
  describeApproval,
  diffLine,
  isDiff,
  type PendingApproval,
  sessionChoice,
  showExactly,
} from "@enzo/chat";
import type { SessionApproval } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";

/** A text diff the user can read: one line each, added lines green, removed red (ADR 0041). */
function Diff({ text }: { text: string }) {
  return (
    <figure className="diff" aria-label="Changes">
      <pre>
        {text.split("\n").map((line, i) => {
          const kind = diffLine(line);
          return (
            // biome-ignore lint/suspicious/noArrayIndexKey: lines of one fixed text
            <span key={i} className={`diff-line ${kind}`}>
              {kind === "added" || kind === "removed" ? (
                <span className="sr-only">{kind === "added" ? "Added: " : "Removed: "}</span>
              ) : null}
              {line || " "}
              {"\n"}
            </span>
          );
        })}
      </pre>
    </figure>
  );
}

/**
 * What the user approved for this session in this chat, each with a button that makes Enzo ask
 * again (ADR 0049). Reloads whenever `version` changes (a decision, a step a rule let through).
 * Pass the chat's items: a new list on every change. A count can come back to the same number
 * when a decision and the reply after it arrive together, and then nothing reloads.
 */
export function SessionApprovals({
  client,
  chat,
  version,
}: {
  client: ApprovalsClient;
  chat: string | null;
  version: unknown;
}) {
  const [all, setAll] = useState<SessionApproval[]>([]);
  const load = useCallback(async () => {
    setAll(chat ? await client.sessionApprovals(chat).catch(() => []) : []);
  }, [client, chat]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the reload signal
  useEffect(() => {
    void load();
  }, [load, version]);
  if (!chat || all.length === 0) return null;
  return (
    <section className="session-approvals" aria-label="Approved for this session">
      <p className="label">Approved for this session in this chat</p>
      <ul>
        {all.map((g) => (
          <li key={g.id}>
            <span>{g.words}</span>
            <button
              type="button"
              onClick={async () => {
                await client.revokeSessionApproval(chat, g.id);
                await load();
              }}
            >
              Ask again
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The exact action waiting for a yes or no, with its exact details (spec §12.3). */
export function ApprovalCard({
  approval: a,
  busy = false,
  onDecide,
}: {
  approval: PendingApproval;
  /** Its answer is on its way: the buttons wait (#139). */
  busy?: boolean;
  /** `session`: approved for this session too (ADR 0049). */
  onDecide: (approved: boolean, session?: boolean) => void;
}) {
  const choice = sessionChoice(a);
  return (
    <section className="approval" aria-label="Approval needed">
      <h2 className="ask">
        <span className="soft">Approve this action? </span>
        <span className="summary">{describeApproval(a)}</span>
      </h2>
      {a.privacy.length > 0 && (
        <ul className="privacy" aria-label="Private details">
          {a.privacy.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <p className="label">Exact details</p>
      {/* All of it, with runs of spaces and hidden characters marked (security review L7). */}
      <pre>{showExactly(JSON.stringify(a.arguments, null, 2), Number.POSITIVE_INFINITY)}</pre>
      {a.detail && (
        <details open className="approval-detail">
          <summary>What it changes</summary>
          {isDiff(a.detail) ? <Diff text={a.detail} /> : <pre>{a.detail}</pre>}
        </details>
      )}
      <div className="buttons">
        <button type="button" className="keycap" disabled={busy} onClick={() => onDecide(true)}>
          Allow
        </button>
        <button
          type="button"
          className="keycap"
          disabled={busy || !choice.enabled}
          aria-describedby={`session-${a.id}`}
          onClick={() => onDecide(true, true)}
        >
          Allow for this session
        </button>
        <button type="button" className="keycap" disabled={busy} onClick={() => onDecide(false)}>
          Deny
        </button>
      </div>
      <p className="session-note" id={`session-${a.id}`}>
        {choice.enabled
          ? `For this session also approves ${a.session} in this chat, until Enzo restarts.`
          : `Not available for this session: this always asks (${a.alwaysAsks ?? "every time"}).`}
      </p>
    </section>
  );
}
