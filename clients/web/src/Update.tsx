import { reasonOf } from "@enzo/chat";
import type { GatewayClient, UpdateStatus } from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";

/** How often the app asks again while it stays open (the gateway asks PyPI at most every 12 h). */
const CHECK_MS = 60 * 60 * 1000;
/** While the gateway restarts on the new version: how often to look, and for how long. */
const POLL_MS = 1000;
const WAIT_MS = 3 * 60 * 1000;
const LATER = "enzo.update.later";
const HANDOFF = "enzo.update.handoff";

/** What this tab had open and typed, kept across the reload onto the new Enzo. */
export interface Handoff {
  chat: string | null;
  text: string;
}

export type UpdateClient = Pick<GatewayClient, "update" | "applyUpdate" | "health">;

type Step =
  | { kind: "offer" }
  | { kind: "installing" }
  | { kind: "restarting"; version: string }
  | { kind: "failed"; reason: string };

/** What the app knows about a newer Enzo (ADR 0054): read from the gateway when the app opens and
 * every hour, with the steps of installing it. `pending` is a release the user has not put off. */
export interface Update {
  found: UpdateStatus | null;
  step: Step;
  pending: boolean;
  install: () => Promise<void>;
  /** "Later": hidden until a newer release than this one comes out. */
  dismiss: () => void;
}

export function useUpdate(
  client: UpdateClient,
  {
    reload = () => window.location.reload(),
    leaving,
  }: {
    reload?: () => void;
    /** What to keep across the reload (this tab's chat and unsent words). */
    leaving?: () => Handoff;
  } = {},
): Update {
  const [found, setFound] = useState<UpdateStatus | null>(null);
  const [later, setLater] = useState(() => remembered());
  const [step, setStep] = useState<Step>({ kind: "offer" });
  // Read when the reload comes, so a new render never restarts the wait for the gateway.
  const latestReload = useRef(reload);
  latestReload.current = () => {
    if (leaving) handOff(leaving());
    reload();
  };

  useEffect(() => {
    const check = () =>
      client.update().then(setFound, () => {
        // offline or an older gateway: nothing is offered
      });
    check();
    const every = setInterval(check, CHECK_MS);
    return () => clearInterval(every);
  }, [client]);

  useEffect(() => {
    if (step.kind !== "restarting") return;
    let stopped = false;
    const until = Date.now() + WAIT_MS;
    void (async () => {
      while (!stopped && Date.now() < until) {
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
        const health = await client.health().catch(() => null);
        if (health?.version === step.version) {
          if (!stopped) latestReload.current();
          return;
        }
      }
      if (!stopped)
        setStep({
          kind: "failed",
          reason: `Enzo ${step.version} was installed but did not start. Start Enzo again (run enzo).`,
        });
    })();
    return () => {
      stopped = true;
    };
  }, [client, step]);

  const latest = found?.available ? found.latest : null;
  const pending = latest !== null && !(later === latest && step.kind === "offer");
  const install = async () => {
    if (latest === null) return;
    setStep({ kind: "installing" });
    try {
      const done = await client.applyUpdate(latest);
      if (done.restarting) setStep({ kind: "restarting", version: done.version });
      else
        setStep({ kind: "failed", reason: `Nothing new was installed (still ${done.version}).` });
    } catch (e) {
      setStep({ kind: "failed", reason: reasonOf(e) });
    }
  };
  const dismiss = () => {
    if (latest === null) return;
    setLater(latest);
    remember(latest);
    setStep({ kind: "offer" });
  };
  return { found, step, pending, install, dismiss };
}

/** "Enzo 0.3.0 is out": a card at the top of Settings, one click installs it and reloads. */
export function UpdateCard({ update }: { update: Update }) {
  const { found, step, pending, install, dismiss } = update;
  if (!pending || !found || found.latest === null) return null;
  const latest = found.latest;
  return (
    <div className="update" role="status" aria-label="Update">
      <p className="update-title">New version</p>
      <p>
        {step.kind === "installing" ? (
          `Installing Enzo ${latest}… this can take a minute.`
        ) : step.kind === "restarting" ? (
          `Enzo ${step.version} is installed. Restarting…`
        ) : (
          <>
            <strong>Enzo {latest} is out</strong> (you have {found.current}).{" "}
            <a href={found.notes} target="_blank" rel="noopener noreferrer">
              What's new
            </a>
          </>
        )}
      </p>
      {step.kind === "failed" && (
        <p className="why" role="alert">
          {step.reason}
        </p>
      )}
      {!found.can_update && found.how && step.kind === "offer" && (
        <p className="why">{found.how}</p>
      )}
      {(step.kind === "offer" || step.kind === "failed") && (
        <div className="choices">
          {found.can_update && (
            <button type="button" className="primary" onClick={() => void install()}>
              {step.kind === "failed" ? "Try again" : "Update now"}
            </button>
          )}
          <button type="button" className="ghost" onClick={dismiss}>
            Later
          </button>
        </div>
      )}
    </div>
  );
}

function remembered(): string | null {
  try {
    return localStorage.getItem(LATER);
  } catch {
    return null;
  }
}

function remember(version: string) {
  try {
    localStorage.setItem(LATER, version);
  } catch {
    // private window: hidden for this visit only
  }
}

function handOff(h: Handoff) {
  try {
    sessionStorage.setItem(HANDOFF, JSON.stringify(h));
  } catch {
    // storage blocked: the words are lost with the page, as on any reload
  }
}

/** The handoff from before the reload, once (it is removed as it is read). */
export function takeHandoff(): Handoff | null {
  try {
    const raw = sessionStorage.getItem(HANDOFF);
    sessionStorage.removeItem(HANDOFF);
    if (raw === null) return null;
    const h = JSON.parse(raw) as Partial<Handoff>;
    return {
      chat: typeof h.chat === "string" && h.chat ? h.chat : null,
      text: typeof h.text === "string" ? h.text : "",
    };
  } catch {
    return null;
  }
}
