import type { GatewayClient, WebSession } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";
import { Icon } from "./Shell.tsx";

export type SignedInClient = Pick<
  GatewayClient,
  "webSessions" | "endWebSession" | "endOtherWebSessions"
>;

const PHONES = new Set(["iOS", "iPadOS", "Android"]);

/** "Active now", "Active 3 hours ago" or "Active 12 Dec": how long since this browser was used. */
export function lastSeen(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  const mins = Math.round((now.getTime() - then.getTime()) / 60_000);
  // The server writes last seen at most every 10 minutes, so anything inside that is "now".
  if (mins < 15) return "Active now";
  const ago = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (mins < 60) return `Active ${ago.format(-mins, "minute")}`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `Active ${ago.format(-hours, "hour")}`;
  const days = Math.round(hours / 24);
  if (days < 7) return `Active ${ago.format(-days, "day")}`;
  return `Active ${then.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

function signedInOn(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/**
 * Accounts > Signed-in browsers (Hark gap 13): every browser signed in to the web app, so a lost
 * or unknown one can be signed out. Each sign-out asks first, because it can't be undone from here.
 */
export function SignedIn({
  client,
  onSignedOut,
}: {
  client: SignedInClient;
  /** This browser was signed out (its own row was ended). */
  onSignedOut: () => void;
}) {
  const [list, setList] = useState<WebSession[] | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setList(await client.webSessions());
  }, [client]);

  useEffect(() => {
    let live = true;
    load().catch((e: unknown) => {
      if (live)
        setError(`Couldn't load the signed-in browsers: ${e instanceof Error ? e.message : e}`);
    });
    return () => {
      live = false;
    };
  }, [load]);

  const name = (s: WebSession) => `${s.browser} on ${s.os}`;

  const end = async (s: WebSession) => {
    setAsking(null);
    try {
      await client.endWebSession(s.id);
      if (s.this_browser) {
        onSignedOut();
        return;
      }
      setError(null);
      setNotice(`Signed out ${name(s)}.`);
      await load();
    } catch (e: unknown) {
      setError(`Couldn't sign out ${name(s)}: ${e instanceof Error ? e.message : e}`);
    }
  };

  const endOthers = async () => {
    setAsking(null);
    try {
      const n = await client.endOtherWebSessions();
      setError(null);
      setNotice(n === 1 ? "Signed out 1 other browser." : `Signed out ${n} other browsers.`);
      await load();
    } catch (e: unknown) {
      setError(`Couldn't sign out the other browsers: ${e instanceof Error ? e.message : e}`);
    }
  };

  const others = list?.filter((s) => !s.this_browser).length ?? 0;

  return (
    <section className="signed-in" aria-label="Signed-in browsers">
      <h3>Signed-in browsers</h3>
      <p className="muted">
        Sign out any you don't know or no longer use. Signing in again needs a new link from{" "}
        <code>enzo web</code>.
      </p>
      {error && <p role="alert">{error}</p>}
      {notice && !error && (
        <p role="status" className="muted">
          {notice}
        </p>
      )}
      {list === null && !error && <p className="muted">Loading…</p>}
      {list && list.length > 0 && (
        <ul className="sched-list">
          {list.map((s) => (
            <li key={s.id} className="sched-item browser-item">
              <span className="browser-icon" aria-hidden="true">
                <Icon name={PHONES.has(s.os) ? "phone" : "screen"} />
              </span>
              <span className="browser-text">
                <strong>
                  {name(s)}
                  {s.this_browser && <span className="badge">This browser</span>}
                </strong>
                <small>
                  {lastSeen(s.last_seen_at)} · signed in {signedInOn(s.started_at)}
                </small>
              </span>
              {asking === s.id ? (
                <span className="sched-ask">
                  <button type="button" className="ghost" onClick={() => setAsking(null)}>
                    Keep
                  </button>
                  <button type="button" onClick={() => end(s)}>
                    {s.this_browser ? "Sign out here" : "Sign out"}
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className="ghost"
                  aria-label={`Sign out ${name(s)}`}
                  onClick={() => setAsking(s.id)}
                >
                  Sign out
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {others > 0 &&
        (asking === "others" ? (
          <div className="buttons">
            <span>
              Sign out {others === 1 ? "the other browser" : `all ${others} other browsers`}?
            </span>
            <button type="button" className="ghost" onClick={() => setAsking(null)}>
              Keep them
            </button>
            <button type="button" onClick={endOthers}>
              Sign them out
            </button>
          </div>
        ) : (
          <div className="buttons">
            <button type="button" className="ghost" onClick={() => setAsking("others")}>
              Sign out all other browsers
            </button>
          </div>
        ))}
    </section>
  );
}
