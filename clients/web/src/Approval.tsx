import {
  type ApprovalsClient,
  describeApproval,
  diffLine,
  isDiff,
  type PendingApproval,
  sessionChoice,
  showExactly,
  type TypedSignIn,
} from "@enzo/chat";
import type { SessionApproval } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useId, useState } from "react";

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

/** An email Enzo asks to send, reply with or save as a draft, read from the card's exact
 * arguments; null for any other action. */
export interface EmailDraft {
  kind: "send" | "reply" | "draft";
  to: string[];
  cc: string[];
  bcc: string[];
  /** null for a reply, which keeps its thread's subject. */
  subject: string | null;
  body: string;
}

const EMAIL_TOOLS: Record<string, EmailDraft["kind"]> = {
  gmail_send_message: "send",
  gmail_reply: "reply",
  gmail_create_draft: "draft",
};

const list = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];

export function emailDraft(a: PendingApproval): EmailDraft | null {
  const kind = EMAIL_TOOLS[a.tool];
  const body = a.arguments.body;
  if (!kind || typeof body !== "string") return null;
  const subject = a.arguments.subject;
  return {
    kind,
    to: list(a.arguments.to),
    cc: list(a.arguments.cc),
    bcc: list(a.arguments.bcc),
    subject: typeof subject === "string" ? subject : kind === "reply" ? null : "",
    body,
  };
}

const ASK: Record<EmailDraft["kind"], string> = {
  send: "Send this email?",
  reply: "Send this reply?",
  draft: "Save this draft in Gmail?",
};
const YES: Record<EmailDraft["kind"], string> = {
  send: "Send",
  reply: "Send",
  draft: "Save draft",
};
const NO: Record<EmailDraft["kind"], string> = {
  send: "Don't send",
  reply: "Don't send",
  draft: "Don't save",
};

const words = (all: string): string[] =>
  all
    .split(/[,;\n]/)
    .map((w) => w.trim())
    .filter(Boolean);

/**
 * What the user asks for instead, in their own words: Enzo prepares it again and a new card shows
 * its exact content for a yes. Editing never changes what the card in front of the user approves.
 */
export function editedAsk(d: EmailDraft): string {
  const lead = {
    send: "Don't send that email. Send this one instead:",
    reply: "Don't send that reply. Reply with this instead:",
    draft: "Don't save that draft. Save this one instead:",
  }[d.kind];
  const head = [
    `To: ${d.to.join(", ")}`,
    ...(d.cc.length ? [`Cc: ${d.cc.join(", ")}`] : []),
    ...(d.bcc.length ? [`Bcc: ${d.bcc.join(", ")}`] : []),
    ...(d.subject === null ? [] : [`Subject: ${d.subject}`]),
  ];
  return `${lead}\n${head.join("\n")}\n\n${d.body}`;
}

/** One line of the email's head: its label, and the exact value (security review L7). */
function Head({ label, value }: { label: string; value: string }) {
  return (
    <div className="draft-head">
      <dt>{label}</dt>
      <dd>{showExactly(value, Number.POSITIVE_INFINITY)}</dd>
    </div>
  );
}

/** An email waiting for a yes, laid out as the email: To, Subject and the body, each exactly as
 * it would go. Edit turns it into fields; sending the edit asks Enzo for a new card. */
function DraftCard({
  approval: a,
  draft: d,
  busy,
  onDecide,
  onEdit,
}: {
  approval: PendingApproval;
  draft: EmailDraft;
  busy: boolean;
  onDecide: (approved: boolean, session?: boolean) => void;
  onEdit?: ((ask: string) => void) | undefined;
}) {
  const [editing, setEditing] = useState<EmailDraft | null>(null);
  const id = useId();
  const intro = a.detail?.split("\n")[0] ?? null;
  if (editing && onEdit) {
    const set = (change: Partial<EmailDraft>) => setEditing({ ...editing, ...change });
    const done = (e: FormEvent) => {
      e.preventDefault();
      onEdit(editedAsk(editing));
    };
    return (
      <form className="approval draft editing" aria-label="Edit the email" onSubmit={done}>
        <h2 className="ask">Edit the email</h2>
        <label htmlFor={`${id}-to`}>To</label>
        <input
          id={`${id}-to`}
          value={editing.to.join(", ")}
          onChange={(e) => set({ to: words(e.target.value) })}
        />
        <label htmlFor={`${id}-cc`}>Cc</label>
        <input
          id={`${id}-cc`}
          value={editing.cc.join(", ")}
          onChange={(e) => set({ cc: words(e.target.value) })}
        />
        {editing.subject !== null && (
          <>
            <label htmlFor={`${id}-subject`}>Subject</label>
            <input
              id={`${id}-subject`}
              value={editing.subject}
              onChange={(e) => set({ subject: e.target.value })}
            />
          </>
        )}
        <label htmlFor={`${id}-body`}>Message</label>
        <textarea
          id={`${id}-body`}
          rows={8}
          value={editing.body}
          onChange={(e) => set({ body: e.target.value })}
        />
        <p className="session-note">
          Enzo prepares it again and shows the new email here for your yes. Nothing goes until then.
        </p>
        <div className="buttons">
          <button type="submit" className="keycap send" disabled={busy}>
            Ask Enzo to change it
          </button>
          <button type="button" className="keycap" onClick={() => setEditing(null)}>
            Cancel
          </button>
        </div>
      </form>
    );
  }
  return (
    <section className="approval draft" aria-label="Approval needed">
      <h2 className="ask">{ASK[d.kind]}</h2>
      {intro && <p className="draft-intro">{showExactly(intro)}</p>}
      {a.privacy.length > 0 && (
        <ul className="privacy" aria-label="Private details">
          {a.privacy.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <article className="draft-mail" aria-label="The email">
        <dl>
          {d.to.length > 0 && <Head label="To" value={d.to.join(", ")} />}
          {d.cc.length > 0 && <Head label="Cc" value={d.cc.join(", ")} />}
          {d.bcc.length > 0 && <Head label="Bcc" value={d.bcc.join(", ")} />}
          {d.subject !== null && <Head label="Subject" value={d.subject || "(no subject)"} />}
        </dl>
        <pre className="draft-body">{showExactly(d.body, Number.POSITIVE_INFINITY)}</pre>
      </article>
      <details className="approval-detail">
        <summary>Exact details</summary>
        <pre>{showExactly(JSON.stringify(a.arguments, null, 2), Number.POSITIVE_INFINITY)}</pre>
      </details>
      <div className="buttons">
        <button
          type="button"
          className="keycap send"
          disabled={busy}
          onClick={() => onDecide(true)}
        >
          {YES[d.kind]}
        </button>
        {onEdit && (
          <button type="button" className="keycap" disabled={busy} onClick={() => setEditing(d)}>
            Edit
          </button>
        )}
        <button type="button" className="keycap" disabled={busy} onClick={() => onDecide(false)}>
          {NO[d.kind]}
        </button>
      </div>
    </section>
  );
}

/** The exact action waiting for a yes or no, with its exact details (spec §12.3). An email shows
 * as the email, with an Edit that asks Enzo for a new card (never changes this one). */
export function ApprovalCard({
  approval: a,
  busy = false,
  onDecide,
  onEdit,
}: {
  approval: PendingApproval;
  /** Its answer is on its way: the buttons wait (#139). */
  busy?: boolean;
  /** `session`: approved for this session too (ADR 0049). `typed`: a one-time sign-in card's
   * username and password (reference-app gap 2). */
  onDecide: (approved: boolean, session?: boolean, typed?: TypedSignIn) => void;
  /** An edited email, in the user's words: say no to this card and send them as a message. */
  onEdit?: (ask: string) => void;
}) {
  if (a.login) return <SignInCard approval={a} busy={busy} onDecide={onDecide} />;
  const draft = emailDraft(a);
  const choice = sessionChoice(a);
  // An email always asks again, so the card has no "for this session" (ADR 0049).
  if (draft && !choice.enabled)
    return <DraftCard approval={a} draft={draft} busy={busy} onDecide={onDecide} onEdit={onEdit} />;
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

/** The site a card is for, as people read it: "example.com", not "https://example.com". */
export function siteName(site: string | null): string {
  if (!site) return "this site";
  try {
    return new URL(site).host.replace(/^www\./, "");
  } catch {
    return site;
  }
}

/**
 * A one-time sign-in card (reference-app gap 2): no saved login fits, so the user types one here. It goes
 * to the gateway, which fills it once and keeps nothing; it never goes into the chat or to the
 * model. There is no "for this session": each sign-in asks.
 */
function SignInCard({
  approval: a,
  busy,
  onDecide,
}: {
  approval: PendingApproval;
  busy: boolean;
  onDecide: (approved: boolean, session?: boolean, typed?: TypedSignIn) => void;
}) {
  const id = useId();
  const [username, setUsername] = useState(a.login?.usernameHint ?? "");
  const [password, setPassword] = useState("");
  const site = siteName(a.login?.site ?? null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!password || busy) return;
    onDecide(true, false, { username, password });
    // Nothing typed stays on the page once it is sent.
    setPassword("");
  };
  return (
    <section className="approval sign-in-card" aria-label="Sign-in needed">
      <h2 className="ask">
        <span className="soft">Sign in to </span>
        <span className="summary">{site}</span>
      </h2>
      <p className="muted">
        Enzo fills this in once on {site}, then forgets it. It isn't saved, and Enzo never sees it.
      </p>
      <form onSubmit={submit}>
        <label htmlFor={`${id}-user`}>Username or email</label>
        <input
          id={`${id}-user`}
          autoComplete="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          disabled={busy}
        />
        <label htmlFor={`${id}-pass`}>Password</label>
        <input
          id={`${id}-pass`}
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          disabled={busy}
        />
        <div className="buttons">
          <button type="submit" className="keycap" disabled={busy || !password}>
            Sign in
          </button>
          <button type="button" className="keycap" disabled={busy} onClick={() => onDecide(false)}>
            Deny
          </button>
        </div>
      </form>
      <details className="approval-detail">
        <summary>Exact details</summary>
        <pre>{showExactly(JSON.stringify(a.arguments, null, 2), Number.POSITIVE_INFINITY)}</pre>
      </details>
    </section>
  );
}
