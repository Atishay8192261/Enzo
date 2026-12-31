import { type AccountsClient, reasonOf, signInWithChatGPT } from "@enzo/chat";
import type { GatewayClient } from "@enzo/sdk";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";
import type { SettingsSection } from "./Settings.tsx";

export type FirstRunClient = Pick<GatewayClient, "finishSetup"> &
  Partial<Pick<GatewayClient, "callMe">> &
  Pick<AccountsClient, "startChatGPTSignIn" | "chatGPTSignIn"> &
  Partial<Pick<AccountsClient, "cancelChatGPTSignIn">>;

/** The steps, in order. The sky goes from night to day as they go by. */
const STEPS = ["hello", "name", "brain", "yours", "try"] as const;
type Step = (typeof STEPS)[number];

/** First things to ask: each gets a real answer with no other app connected. */
export const FIRST_ASKS = [
  "What's in the news today?",
  "Plan a relaxed Saturday for me",
  "What can you do for me?",
] as const;

/** The services offered in "Make Enzo yours", each opening where it is set up. */
const YOURS: readonly {
  name: string;
  label: string;
  what: string;
  section: SettingsSection;
}[] = [
  { name: "google", label: "Google", what: "Mail, calendar and Drive", section: "Accounts" },
  { name: "github", label: "GitHub", what: "Issues and pull requests", section: "Accounts" },
  { name: "phone", label: "Phone pings", what: "When Enzo needs your yes", section: "Phone" },
];

/** A tab opened inside the click (so it is not blocked), cut off from this page. */
function blankTab(): Window | null {
  const tab = window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  return tab;
}

/** Enzo's mark: a ring with the horizon, and a sun that rises behind it as the page opens. */
export function RisingMark({ size = 88 }: { size?: number }) {
  return (
    <svg className="fr-mark" viewBox="0 0 100 100" width={size} height={size} aria-hidden="true">
      <defs>
        <clipPath id="fr-ring">
          <circle cx="50" cy="50" r="40.5" />
        </clipPath>
        <linearGradient id="fr-sun" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffd79a" />
          <stop offset="1" stopColor="#f08a6c" />
        </linearGradient>
      </defs>
      <circle cx="50" cy="50" r="40.5" fill="none" stroke="currentColor" strokeWidth="7" />
      <g clipPath="url(#fr-ring)">
        <circle className="fr-sun" cx="50" cy="56" r="15" fill="url(#fr-sun)" />
        <path fill="currentColor" d="M0 62C30 50 70 50 100 62V100H0Z" />
      </g>
    </svg>
  );
}

/** How long the step being left stays (firstrun.css: it is gone after 0.22 s). */
const LEAVE_MS = 260;

/** Motion is on: no "reduce motion" setting, and a browser that can tell. */
function moves(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** The night sky the first run starts in, with its stars and the glow of the coming sun. */
function FirstSky({ step }: { step: number }) {
  return (
    <div className="fr-sky" aria-hidden="true" data-step={step}>
      <div className="fr-sky-layer night" />
      <div className="fr-sky-layer dawn" />
      <div className="fr-sky-layer day" />
      <div className="fr-stars" />
      <div className="fr-glow" />
    </div>
  );
}

/** Shown to a browser with no sign-in yet: the same night sky, and the one command to run. */
export function SignedOut({ onShown }: { onShown?: () => void } = {}) {
  // A browser that is not signed in keeps no one's unsent words (case A7).
  useEffect(() => onShown?.(), [onShown]);
  return (
    <div className="first-run signed-out" data-step={0}>
      <FirstSky step={0} />
      <main className="fr-page" role="alert">
        <RisingMark />
        <h1 className="fr-title">Enzo</h1>
        <p>Open Enzo from your terminal to sign in this browser:</p>
        <code className="fr-command">enzo web</code>
      </main>
    </div>
  );
}

/**
 * The first run on the web: hello, the user's name, a model to think with, what to connect, then
 * a first ask that gets a real answer. Every step can be skipped; "Skip setup" ends it. Shown
 * until setup is finished once (``/setup/done``), so it never comes back after.
 */
export function FirstRun({
  client,
  modelReady,
  onSettings,
  onAsk,
  onDone,
}: {
  client: FirstRunClient;
  /** A model account is connected: the brain step shows it is done. */
  modelReady: boolean;
  /** Opens Settings on a section, over the first run (which waits behind it). */
  onSettings: (section: SettingsSection) => void;
  /** Setup finished with a first ask: the chat opens and sends it. */
  onAsk: (text: string) => void;
  /** Setup finished (or skipped): Home opens. */
  onDone: () => void;
}) {
  const [at, setAt] = useState(0);
  const step: Step = STEPS[at] ?? "hello";
  const [name, setName] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [savingName, setSavingName] = useState(false);
  const [signIn, setSignIn] = useState<{ text: string; link?: string; error?: boolean } | null>(
    null,
  );
  const [signingIn, setSigningIn] = useState(false);
  const stop = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // Leaving these steps does not end a sign-in: it finishes in Enzo, only not here.
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  // Each step's heading takes focus, so a screen reader hears where the user is.
  useEffect(() => {
    if (at > 0) heading.current?.focus();
  }, [at]);

  // The step being left stays a moment, sliding away while the next one comes in, so the steps
  // flow into each other. Not with reduced motion, where each step simply replaces the last.
  // `dir` is how the step leaves; `came` is how it arrived, which its words keep animating by.
  const [leaving, setLeaving] = useState<{
    step: Step;
    dir: "on" | "back";
    came: "on" | "back";
  } | null>(null);
  /** How the step showing now arrived, or null for the first step on opening. */
  const [came, setCame] = useState<"on" | "back" | null>(null);
  const leave = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => clearTimeout(leave.current ?? undefined), []);
  const moveTo = (to: number) => {
    const from = at;
    const target = Math.max(0, Math.min(to, STEPS.length - 1));
    if (target === from) return;
    const dir = target > from ? "on" : "back";
    if (moves()) {
      clearTimeout(leave.current ?? undefined);
      setLeaving({ step: STEPS[from] ?? "hello", dir, came: came ?? "on" });
      leave.current = setTimeout(() => setLeaving(null), LEAVE_MS);
      setCame(dir);
    }
    setAt(target);
  };
  const next = () => moveTo(at + 1);
  const back = () => moveTo(at - 1);
  const finish = (then: () => void) => {
    void client.finishSetup().catch(() => undefined);
    then();
  };

  const keepName = async (e: FormEvent) => {
    e.preventDefault();
    const typed = name.trim();
    if (!typed) return next();
    if (!client.callMe) {
      setSaved(typed);
      return next();
    }
    setSavingName(true);
    setNameError(null);
    try {
      await client.callMe(typed);
      setSaved(typed);
      next();
    } catch (err: unknown) {
      setNameError(reasonOf(err));
    } finally {
      setSavingName(false);
    }
  };

  const continueWithChatGPT = () => {
    const tab = blankTab();
    const abort = new AbortController();
    stop.current = abort;
    setSigningIn(true);
    setSignIn({ text: "Opening ChatGPT…" });
    void signInWithChatGPT(client, {
      signal: abort.signal,
      open: (url) => {
        if (tab) tab.location.href = url;
        else throw new Error("no tab");
      },
      waiting: (url) =>
        setSignIn({ text: "Finish signing in with ChatGPT in the new tab.", link: url }),
    }).then((result) => {
      if (result.cancelled) tab?.close();
      if (!here.current) return;
      setSigningIn(false);
      setSignIn(
        result.ok ? { text: "Connected." } : { text: result.text, error: !result.cancelled },
      );
      if (result.ok) next();
    });
  };

  const body: Record<Step, ReactNode> = {
    hello: (
      <>
        <RisingMark />
        <h1 className="fr-title fr-in">Enzo</h1>
        <p className="fr-lede fr-in">Your own agent. It wakes up with you.</p>
        <p className="fr-small fr-in">
          Runs on your computer. Remembers what matters. Asks before it acts.
        </p>
        <button type="button" className="fr-go fr-in" onClick={next}>
          Wake Enzo up
        </button>
      </>
    ),
    name: (
      <form className="fr-form" onSubmit={keepName}>
        <h2 ref={heading} tabIndex={-1} className="fr-in">
          What should I call you?
        </h2>
        <p className="fr-in">
          I'll keep it in my memory.
          <br />
          You can change or forget it any time.
        </p>
        <input
          className="fr-field fr-in"
          aria-label="Your name"
          placeholder="Your first name"
          autoComplete="given-name"
          maxLength={40}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        {nameError && (
          <p className="fr-error" role="alert">
            {nameError}
          </p>
        )}
        <button type="submit" className="fr-go fr-in" disabled={savingName}>
          {savingName ? "Saving…" : name.trim() ? "Next" : "Skip"}
        </button>
      </form>
    ),
    brain: (
      <>
        <h2 ref={heading} tabIndex={-1} className="fr-in">
          Give Enzo a brain
        </h2>
        <p className="fr-in">
          Enzo thinks with your own model account. Your keys stay in your computer's vault.
        </p>
        {modelReady ? (
          <>
            <p className="fr-ok fr-in" role="status">
              <span className="fr-check" aria-hidden="true" /> A model account is connected.
            </p>
            <button type="button" className="fr-go dark fr-in" onClick={next}>
              Next
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className={signingIn ? "fr-go dark fr-in fr-waiting" : "fr-go dark fr-in"}
              onClick={continueWithChatGPT}
              disabled={signingIn}
            >
              Continue with ChatGPT
            </button>
            {signIn && (
              <p className={signIn.error ? "fr-error" : "fr-note"} role="status">
                {signIn.text}{" "}
                {signIn.link && (
                  <a href={signIn.link} target="_blank" rel="noreferrer">
                    Open the sign-in page
                  </a>
                )}
                {signingIn && signIn.link && (
                  <>
                    {" · "}
                    <button type="button" className="fr-link" onClick={() => stop.current?.abort()}>
                      Cancel
                    </button>
                  </>
                )}
              </p>
            )}
            <button type="button" className="fr-link fr-in" onClick={() => onSettings("Accounts")}>
              Use another account or an API key
            </button>
            <button type="button" className="fr-link fr-in" onClick={next}>
              Later
            </button>
          </>
        )}
      </>
    ),
    yours: (
      <>
        <h2 ref={heading} tabIndex={-1} className="fr-in">
          Make Enzo yours
        </h2>
        <p className="fr-in">Each one is optional. Add them any time in Settings.</p>
        <ul className="fr-rows">
          {YOURS.map((y) => (
            <li key={y.name} className="fr-in">
              <button type="button" className="fr-row" onClick={() => onSettings(y.section)}>
                {y.name === "phone" ? (
                  <span className="brand-mark fr-bell" aria-hidden="true" />
                ) : (
                  <BrandMark name={y.name} label={y.label} />
                )}
                <span className="fr-row-text">
                  <b>{y.label}</b>
                  <small>{y.what}</small>
                </span>
                <span className="fr-row-go">{y.name === "phone" ? "Set up" : "Connect"}</span>
              </button>
            </li>
          ))}
        </ul>
        <p className="fr-promise fr-in">
          I ask before I send, pay or delete anything. Say /forget and I forget it.
        </p>
        <button type="button" className="fr-go dark fr-in" onClick={next}>
          Next
        </button>
      </>
    ),
    try: (
      <>
        <h2 ref={heading} tabIndex={-1} className="fr-in">
          {saved ? `Hi ${saved}. I'm awake.` : "I'm awake."}
        </h2>
        {modelReady ? (
          <>
            <p className="fr-in">Pick one to see what I can do.</p>
            <ul className="fr-chips">
              {FIRST_ASKS.map((ask) => (
                <li key={ask} className="fr-in">
                  <button type="button" onClick={() => finish(() => onAsk(ask))}>
                    {ask}
                  </button>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="fr-in">Connect a model account and I can start helping.</p>
        )}
        <button type="button" className="fr-go dark fr-in" onClick={() => finish(onDone)}>
          Go to Home
        </button>
      </>
    ),
  };

  return (
    <div
      className="first-run"
      data-step={at}
      role="dialog"
      aria-modal="true"
      aria-label="Set up Enzo"
    >
      <FirstSky step={at} />
      <div className="fr-top">
        {/* Always there, so it fades in and out rather than popping; hidden and inert on hello. */}
        <button
          type="button"
          className="fr-link fr-back"
          onClick={back}
          aria-hidden={at === 0 ? true : undefined}
          inert={at === 0}
          tabIndex={at === 0 ? -1 : undefined}
        >
          Back
        </button>
        <button type="button" className="fr-link fr-skip" onClick={() => finish(onDone)}>
          Skip setup
        </button>
      </div>
      {/* One list, keyed by step: the step being left keeps its very node (React matches the
          key), so what is on screen, the rising sun or words still coming in, carries on as it
          slides away instead of starting over. */}
      {[
        leaving && leaving.step !== step ? (
          <main
            className="fr-page fr-leaving"
            key={leaving.step}
            data-step-name={leaving.step}
            data-dir={leaving.came}
            data-leave={leaving.dir}
            aria-hidden="true"
            inert
          >
            {body[leaving.step]}
          </main>
        ) : null,
        <main
          className="fr-page"
          key={step}
          data-step-name={step}
          data-dir={came ?? "on"}
          data-moved={came ? "yes" : undefined}
        >
          {body[step]}
        </main>,
      ]}
      <ol className="fr-dots" aria-label={`Step ${at + 1} of ${STEPS.length}`}>
        {STEPS.map((s, i) => (
          <li key={s} data-on={i === at} />
        ))}
      </ol>
    </div>
  );
}
