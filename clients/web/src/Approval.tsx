import { describeApproval, diffLine, isDiff, type PendingApproval } from "@enzo/chat";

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

/** The exact action waiting for a yes or no, with its exact details (spec §12.3). */
export function ApprovalCard({
  approval: a,
  onDecide,
}: {
  approval: PendingApproval;
  onDecide: (approved: boolean) => void;
}) {
  return (
    <section className="approval" aria-label="Approval needed">
      <h2>Approve this action?</h2>
      <p className="summary">{describeApproval(a)}</p>
      {a.privacy.length > 0 && (
        <ul className="privacy" aria-label="Private details">
          {a.privacy.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <p className="label">Exact details</p>
      <pre>{JSON.stringify(a.arguments, null, 2)}</pre>
      {a.detail && (
        <details open className="approval-detail">
          <summary>What it changes</summary>
          {isDiff(a.detail) ? <Diff text={a.detail} /> : <pre>{a.detail}</pre>}
        </details>
      )}
      <div className="buttons">
        <button type="button" className="primary" onClick={() => onDecide(true)}>
          Approve
        </button>
        <button type="button" onClick={() => onDecide(false)}>
          Decline
        </button>
      </div>
    </section>
  );
}
