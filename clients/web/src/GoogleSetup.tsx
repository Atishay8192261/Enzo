/**
 * The one-time Google setup, shown when Google asks for the user's own OAuth client: Google's
 * quick setup first (one page that turns on the services and makes the client), the steps by
 * hand when that page is not open to them, then the client ID and secret (or the client file).
 * docs/connectors/google.md has the same steps; ADR 0026 says why the client is the user's own.
 */
import { type FormEvent, useState } from "react";

const CONSOLE = "https://console.cloud.google.com";

/** Google's quick setup for one's own account: it turns on the services and makes the client. */
export const QUICK_SETUP = `${CONSOLE}/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType=desktop&isAgent=true`;

/** Gmail, Calendar and Drive, and Google's MCP servers for them, turned on in one page. */
const SERVICES = [
  "gmail.googleapis.com",
  "calendar-json.googleapis.com",
  "drive.googleapis.com",
  "gmailmcp.googleapis.com",
  "calendarmcp.googleapis.com",
  "drivemcp.googleapis.com",
];

/** What Enzo asks Google for (server/src/enzo/accounts/google.py, SERVICE_SCOPES). */
export const SCOPES = [
  "gmail.messages.readonly",
  "gmail.send",
  "gmail.drafts.create",
  "calendar.events.readonly",
  "calendar.events",
  "calendar.calendarlist.readonly",
  "calendar.events.freebusy",
  "drive.readonly",
  "drive.file",
].map((s) => `https://www.googleapis.com/auth/${s}`);

const ID_END = ".apps.googleusercontent.com";
const ID = /^[0-9A-Za-z._-]+\.apps\.googleusercontent\.com$/;
const SECRET = /^[A-Za-z0-9_-]{16,128}$/;

/**
 * What is wrong with a pasted client ID and secret, in plain words, or null. Either order is
 * fine. It never repeats what was pasted. The gateway checks again (parse_client).
 */
export function clientProblem(id: string, secret: string): string | null {
  const words = [id, secret].map((w) => w.trim().replace(/^["']|["']$/g, "")).filter(Boolean);
  if (words.length === 0) return "Paste the client ID and the client secret.";
  const ids = words.filter((w) => w.endsWith(ID_END));
  const others = words.filter((w) => !w.endsWith(ID_END));
  if (ids.length === 0)
    return `That client ID doesn't look right: it ends in ${ID_END}. Copy it again from Google.`;
  if (ids.length > 1) return "Both boxes hold a client ID. Put the client secret in one of them.";
  if (others.length === 0)
    return "Add the client secret too. If Google no longer shows it, open the client and choose Add secret.";
  if (!ID.test(ids[0] ?? ""))
    return `That client ID doesn't look right: it ends in ${ID_END}. Copy it again from Google.`;
  if (!SECRET.test(others[0] ?? ""))
    return "That client secret doesn't look right: copy it again. New ones start with GOCSPX-.";
  return null;
}

function Copy({ text, what }: { text: string; what: string }) {
  const [done, setDone] = useState<"" | "Copied" | "Couldn't copy">("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setDone("Copied");
    } catch {
      setDone("Couldn't copy");
    }
  };
  return (
    <button
      type="button"
      className="copy-chip"
      aria-label={`Copy ${what}`}
      onClick={() => void copy()}
    >
      {done || "Copy"}
    </button>
  );
}

function Open({ href, children }: { href: string; children: string }) {
  return (
    <a className="open-link" href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

export function GoogleSetup({
  disabled,
  onSubmit,
}: {
  disabled: boolean;
  /** The client as the gateway takes it: the file's JSON, or the ID and secret on one line. */
  onSubmit: (client: string) => Promise<void>;
}) {
  const [id, setId] = useState("");
  const [secret, setSecret] = useState("");
  const [file, setFile] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const submitPair = (e: FormEvent) => {
    e.preventDefault();
    const wrong = clientProblem(id, secret);
    setProblem(wrong);
    if (wrong) return;
    const pair = `${id.trim()} ${secret.trim()}`;
    setSecret(""); // out of the page before the request even starts
    setId("");
    void onSubmit(pair);
  };

  const submitFile = (e: FormEvent) => {
    e.preventDefault();
    const value = file.trim();
    setFile("");
    if (value) void onSubmit(value);
  };

  return (
    <div className="google-setup">
      <ol>
        <li>
          <Open href={QUICK_SETUP}>Open Google's quick setup</Open> with the Google account Enzo
          should use.
        </li>
        <li>
          Pick a project, or make one named <code>Enzo</code>{" "}
          <Copy text="Enzo" what="the name Enzo" />
        </li>
        <li>
          Name the client <code>Enzo</code> and keep <b>Use this client for an AI-powered agent</b>{" "}
          ticked. No redirect URL is needed.
        </li>
        <li>Agree to Google's policy and press Continue.</li>
        <li>Copy the Client ID and Client Secret into the boxes below.</li>
      </ol>
      <form className="google-client" onSubmit={submitPair} aria-label="Your Google client">
        <input
          type="text"
          aria-label="Client ID"
          placeholder={`Client ID (ends in ${ID_END})`}
          autoComplete="off"
          spellCheck={false}
          value={id}
          onChange={(e) => {
            setId(e.target.value);
            setProblem(null);
          }}
          disabled={disabled}
        />
        <input
          type="password"
          aria-label="Client secret"
          placeholder="Client secret (GOCSPX-…)"
          autoComplete="off"
          spellCheck={false}
          value={secret}
          onChange={(e) => {
            setSecret(e.target.value);
            setProblem(null);
          }}
          disabled={disabled}
        />
        <button type="submit" disabled={disabled || !id.trim() || !secret.trim()}>
          Connect
        </button>
      </form>
      {problem && (
        <p className="google-setup-problem" role="alert">
          {problem}
        </p>
      )}
      <details>
        <summary>Quick setup not open to you? Do it by hand</summary>
        <ol>
          <li>
            <Open href={`${CONSOLE}/projectcreate`}>Make a project</Open> named <code>Enzo</code>.
          </li>
          <li>
            <Open href={`${CONSOLE}/flows/enableapi?apiid=${SERVICES.join(",")}`}>
              Turn on Gmail, Calendar and Drive
            </Open>{" "}
            and Google's MCP servers for them.
          </li>
          <li>
            <Open href={`${CONSOLE}/auth/branding`}>Branding</Open>: app name <code>Enzo</code>{" "}
            <Copy text="Enzo" what="the app name" />, your email for both contacts.
          </li>
          <li>
            <Open href={`${CONSOLE}/auth/audience`}>Audience</Open>: External, then add your own
            address under Test users.
          </li>
          <li>
            <Open href={`${CONSOLE}/auth/scopes`}>Data Access</Open>: Add or remove scopes, then
            paste these under Manually add scopes <Copy text={SCOPES.join(",")} what="the scopes" />
          </li>
          <li>
            <Open href={`${CONSOLE}/auth/clients/create`}>Create client</Open>: Desktop app, name{" "}
            <code>Enzo</code>, tick <b>Use this client for an AI-powered agent</b>. No redirect URL
            is needed. Copy the ID and secret into the boxes above.
          </li>
          <li>Optional: Audience, Publish app. In Testing, Google signs you out every 7 days.</li>
        </ol>
      </details>
      <details>
        <summary>Have the client file (JSON)? Paste it instead</summary>
        <form className="google-client" onSubmit={submitFile}>
          <input
            type="password"
            aria-label="Google OAuth client file"
            placeholder="Paste the client file (JSON)"
            autoComplete="off"
            spellCheck={false}
            value={file}
            onChange={(e) => setFile(e.target.value)}
            disabled={disabled}
          />
          <button type="submit" disabled={disabled || !file.trim()}>
            Connect
          </button>
        </form>
      </details>
    </div>
  );
}
