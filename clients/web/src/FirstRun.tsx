import { reasonOf } from "@enzo/chat";
import type { GatewayClient } from "@enzo/sdk";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";
import type { SettingsSection } from "./Settings.tsx";
import { type SignInClient, SignInNotice, type SignInTo, useSignIn } from "./SignIn.tsx";

export type FirstRunClient = Pick<GatewayClient, "finishSetup"> &
  Partial<Pick<GatewayClient, "callMe">> &
  SignInClient;

/** The steps, in order. The sky goes from night to day as they go by. */
const STEPS = ["hello", "name", "brain", "yours", "try"] as const;
type Step = (typeof STEPS)[number];

/** First things to ask: each gets a real answer with no other app connected. */
export const FIRST_ASKS = [
  "What's in the news today?",
  "Plan a relaxed Saturday for me",
  "What can you do for me?",
] as const;

/** The accounts offered in "Make Enzo yours", each signed in to right there. */
const YOURS: readonly { to: SignInTo; label: string; what: string }[] = [
  { to: "google", label: "Google", what: "Mail, calendar and Drive" },
  { to: "github", label: "GitHub", what: "Issues and pull requests" },
];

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
  onGoogleSetup,
  onAccounts,
  onAsk,
  onDone,
}: {
  client: FirstRunClient;
  /** A model account is connected: the brain step shows it is done. */
  modelReady: boolean;
  /** Opens Settings on a section, over the first run (which waits behind it). */
  onSettings: (section: SettingsSection) => void;
  /** This Enzo has no Google sign-in app: opens the steps to make one, the same way. */
  onGoogleSetup: () => void;
  /** An account was connected here: the app reads what it can use now. */
  onAccounts?: () => void;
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
  const heading = useRef<HTMLHeadingElement>(null);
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

  // Leaving a step does not end a sign-in: it finishes in Enzo all the same.
  const { signIn, busy, rows, refresh, notice, noticeFor } = useSignIn(client, {
    onChange: onAccounts,
    onSignedIn: (to) => {
      if (to === "chatgpt" && now.current === "brain") moveTo(STEPS.indexOf("yours"));
    },
    onGoogleSetup,
  });
  const now = useRef(step);
  now.current = step;
  useEffect(() => {
    if (step === "yours") void refresh(); // what is connected already says so
  }, [step, refresh]);
  /** Continue with ChatGPT, and how it goes. */
  const chatGPT = (
    <>
      <button
        type="button"
        className={busy === "openai" ? "fr-go dark fr-in fr-waiting" : "fr-go dark fr-in"}
        onClick={signIn.chatgpt}
        disabled={busy !== null}
      >
        Continue with ChatGPT
      </button>
      {noticeFor === "openai" && <SignInNotice notice={notice} />}
    </>
  );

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
            {chatGPT}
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
            <li key={y.to} className="fr-in">
              {rows?.some((r) => r.provider === y.to && r.connected) ? (
                <div className="fr-row on">
                  <YoursRow name={y.to} label={y.label} what={y.what} go="Connected" />
                </div>
              ) : (
                <button
                  type="button"
                  className="fr-row"
                  disabled={busy !== null}
                  onClick={signIn[y.to]}
                >
                  <YoursRow name={y.to} label={y.label} what={y.what} go="Connect" />
                </button>
              )}
              {noticeFor === y.to && <SignInNotice notice={notice} />}
            </li>
          ))}
          <li className="fr-in">
            <button type="button" className="fr-row" onClick={() => onSettings("Phone")}>
              <YoursRow label="Phone pings" what="When Enzo needs your yes" go="Set up" />
            </button>
          </li>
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
          <>
            <p className="fr-in">Connect a model account and I can start helping.</p>
            {chatGPT}
          </>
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

/** One row of "Make Enzo yours": its mark, its name, what it is for, and what pressing it does. */
function YoursRow({
  name,
  label,
  what,
  go,
}: {
  /** Whose mark; none: the bell. */
  name?: string;
  label: string;
  what: string;
  go: string;
}) {
  return (
    <>
      {name ? (
        <BrandMark name={name} label={label} />
      ) : (
        <span className="brand-mark fr-bell" aria-hidden="true" />
      )}
      <span className="fr-row-text">
        <b>{label}</b>
        <small>{what}</small>
      </span>
      <span className="fr-row-go">{go}</span>
    </>
  );
}
