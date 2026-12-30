import {
  type AccountsClient,
  googleWaiting,
  keyHelp,
  reasonOf,
  type SetupClient,
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  signInWithTavily,
} from "@enzo/chat";
import type { DesktopPermissions, GoogleAccess, ProviderConnection } from "@enzo/sdk";
import { useKeyboard } from "@opentui/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { farFromBrowser } from "./commands.ts";
import { KeyPrompt } from "./KeyPrompt.tsx";
import {
  connectedAs,
  GOOGLE_READY,
  MAC_SETTINGS,
  modelAccounts,
  providerName,
  SEARCH_READY,
  STEPS,
  type StepId,
  stepsFor,
  tour,
} from "./setup.ts";
import { bg, COLOR, fg } from "./theme.ts";

export type SetupScreenClient = AccountsClient & SetupClient;

/** What happens when a choice is picked. */
type Action =
  | { kind: "next" }
  | { kind: "skip" }
  | { kind: "key"; provider: string }
  | { kind: "chatgpt" }
  | { kind: "google"; access: GoogleAccess }
  | { kind: "tavily" }
  | { kind: "github" }
  | { kind: "open"; url: string }
  | { kind: "permissions" }
  | { kind: "recheck"; provider: string; name: string };

interface Choice {
  label: string;
  description?: string;
  action: Action;
}

/** choose: the list · key: the hidden prompt · busy: a check runs, or a browser sign-in waits. */
type Phase =
  | { kind: "choose" }
  | { kind: "key"; provider: string; google?: GoogleAccess }
  | { kind: "busy"; signIn?: boolean };

/** The line under a step: what was checked (✓), what failed and how to fix it (✗), or news. */
interface Note {
  ok: boolean | null;
  text: string;
}

type Mark = "done" | "skipped";

/**
 * The guided first run (decision 2026-12-03, ADR 0048): a model account, then optional steps,
 * each with why, how, a check (✓ or what to fix) and skip; a short tour at the end. Every
 * account is connected with the flows /login uses; keys only ever go through the hidden prompt.
 */
export function Setup({
  client,
  mac,
  openUrl,
  onDone,
}: {
  client: SetupScreenClient;
  /** The step for macOS permissions applies. */
  mac: boolean;
  openUrl: (url: string) => Promise<void>;
  /** Setup was finished (and remembered): open the chat. */
  onDone: () => void;
}) {
  const steps = stepsFor(mac);
  const [at, setAt] = useState(0);
  const [marks, setMarks] = useState<Partial<Record<StepId, Mark>>>({});
  const [phase, setPhase] = useState<Phase>({ kind: "busy" });
  const [note, setNote] = useState<Note | null>(null);
  const [hint, setHint] = useState<string[]>([]);
  const [selected, setSelected] = useState(0);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [permissions, setPermissions] = useState<DesktopPermissions | null>(null);
  const [leaving, setLeaving] = useState(false);
  const last = useRef<Action | null>(null);
  /** The browser sign-in being waited for: Esc ends the wait. */
  const signingIn = useRef<AbortController | null>(null);
  const step = steps[at];

  const connection = (provider: string) =>
    connections.find((c) => c.provider === provider && c.connected);
  const tavilyCanSignIn = connections.some((c) => c.methods.includes("tavily"));
  /** Whose Google sign-in app is used; undefined: none yet, so the steps to make one show. */
  const googleReady = connections.find((c) => c.provider === "google")?.sign_in_app ?? undefined;
  const githubCanSignIn = connections.some(
    (c) => c.provider === "github" && c.methods.includes("github"),
  );

  const reload = useCallback(async () => {
    const all = await client.connections().catch(() => [] as ProviderConnection[]);
    setConnections(all);
    return all;
  }, [client]);

  const done = (id: StepId, text: string) => {
    setMarks((m) => ({ ...m, [id]: "done" }));
    setNote({ ok: true, text });
    setPhase({ kind: "choose" });
    setSelected(0);
  };
  const failed = (id: StepId, why: string) => {
    setMarks((m) => ({ ...m, [id]: undefined }));
    const fix =
      id === "github" && last.current?.kind === "github"
        ? "Make sure you approved access on GitHub, then try again."
        : last.current?.kind === "tavily"
          ? "Finish on Tavily's page in your browser, then try again. Or skip: search works without it."
          : STEPS[id].fix;
    setNote({ ok: false, text: `${why}\n${fix}` });
    setPhase({ kind: "choose" });
    setSelected(0);
  };
  const busy = (text: string) => {
    setNote({ ok: null, text });
    setPhase({ kind: "busy" });
  };
  const waitForBrowser = (text: string) => {
    setNote({ ok: null, text });
    setPhase({ kind: "busy", signIn: true });
  };
  const startSignIn = (text: string) => {
    signingIn.current = new AbortController();
    waitForBrowser(text);
    return signingIn.current.signal;
  };

  /** The existing check for a connected account: /check (a live call to the provider). */
  const check = async (id: StepId, provider: string, name: string) => {
    busy(`Checking ${name}…`);
    try {
      const r = await client.checkConnection(provider);
      const all = await reload();
      const c = all.find((x) => x.provider === provider);
      const who = id === "model" && c ? connectedAs(c) : name;
      if (r.ok) done(id, `${who}: ${r.detail ?? "it works."}`);
      else failed(id, `${who}: ${r.detail ?? "the check failed."}`);
    } catch (e: unknown) {
      failed(id, reasonOf(e));
    }
  };

  const checkPermissions = async () => {
    busy("Checking what macOS allows Enzo…");
    try {
      const p = await client.desktopPermissions();
      setPermissions(p);
      const lines = p.checks.map((c) => `${c.ok ? "✓" : "✗"} ${c.line}`).join("\n");
      if (p.ok) done("mac", `Enzo may use your Mac's apps.\n${lines}`);
      else failed("mac", lines);
    } catch (e: unknown) {
      failed("mac", reasonOf(e));
    }
  };

  // Each step starts by checking what is already set up, with the same checks as /check.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once per step, on entering it
  useEffect(() => {
    if (!step) {
      // The tour fits what is connected now, also what was set up before this run.
      void reload();
      return;
    }
    setNote(null);
    setHint([]);
    setSelected(0);
    last.current = null;
    void (async () => {
      setPhase({ kind: "busy" });
      const all = await reload();
      const has = (p: string) => all.find((c) => c.provider === p && c.connected);
      // A saved account that fails its check can be checked again ("Try again") once it is
      // fixed outside Enzo, without connecting it again.
      const recheck = (provider: string, name: string) => {
        last.current = { kind: "recheck", provider, name };
        return check(step, provider, name);
      };
      if (step === "model") {
        const c = modelAccounts(all).find((x) => x.connected);
        if (c) return recheck(c.provider, connectedAs(c));
      }
      if (step === "search" && has("tavily")) return recheck("tavily", "Tavily");
      if (step === "google" && has("google")) return recheck("google", "Google");
      if (step === "github" && has("github")) return recheck("github", "GitHub");
      if (step === "mac") {
        last.current = { kind: "permissions" };
        return checkPermissions();
      }
      setPhase({ kind: "choose" });
    })();
  }, [at]);

  const next = () => setAt((i) => i + 1);

  const run = (action: Action) => {
    if (!step) return;
    if (action.kind !== "next" && action.kind !== "skip") last.current = action;
    switch (action.kind) {
      case "next":
      case "skip":
        setMarks((m) => ({ ...m, [step]: m[step] === "done" ? "done" : "skipped" }));
        return next();
      case "key": {
        const help = step === "model" ? keyHelp(action.provider) : null;
        setHint(
          help
            ? [
                ...(help.why ? [help.why] : []),
                `Make your ${providerName(action.provider)} API key at:`,
                help.page,
              ]
            : action.provider === "github" && githubCanSignIn
              ? STEPS.github.how
              : action.provider === "tavily" && tavilyCanSignIn
                ? STEPS.search.how
                : [],
        );
        setNote(null);
        return setPhase({ kind: "key", provider: action.provider });
      }
      case "chatgpt":
        return void chatgpt();
      case "google":
        return void google(action.access);
      case "github":
        return void github();
      case "tavily":
        return void tavily();
      case "open":
        void openUrl(action.url).catch(() => {});
        setNote({
          ok: null,
          text: "Opened System Settings. Turn Enzo's app on there, then choose Check again.",
        });
        return;
      case "permissions":
        return void checkPermissions();
      case "recheck":
        return void check(step, action.provider, action.name);
    }
  };

  const chatgpt = async () => {
    const signal = startSignIn("Opening your browser to sign in with ChatGPT…");
    const result = await signInWithChatGPT(client, {
      open: openUrl,
      signal,
      // The link gets its own line: a terminal must never wrap it into other words.
      waiting: (url) =>
        waitForBrowser(
          `Finish signing in with ChatGPT in your browser. If no page opened, go to:\n${url}`,
        ),
    });
    if (signal.aborted && !result.ok) return; // else it connected just before the cancel
    if (!result.ok) return failed("model", result.text);
    await check("model", "openai", "your ChatGPT plan");
  };

  const google = async (access: GoogleAccess) => {
    const signal = startSignIn("Opening your browser to sign in with Google…");
    const result = await signInWithGoogle(client, {
      access,
      open: openUrl,
      signal,
      waiting: (url) => waitForBrowser(googleWaiting(url, googleReady === "enzo")),
    });
    if (signal.aborted && !result.ok) return; // else it connected just before the cancel
    if (result.needsClient) {
      setNote(null);
      setHint([
        "Paste the client ID, then the client secret. The whole client file (.json) works too.",
      ]);
      return setPhase({ kind: "key", provider: "google", google: access });
    }
    if (!result.ok) return failed("google", result.text);
    await check("google", "google", "Google");
  };

  const tavily = async () => {
    const signal = startSignIn("Opening your browser to sign in with Tavily…");
    const result = await signInWithTavily(client, {
      open: openUrl,
      signal,
      waiting: (url) =>
        waitForBrowser(
          `Finish signing in with Tavily in your browser. If no page opened, go to:\n${url}`,
        ),
    });
    if (signal.aborted && !result.ok) return; // else it connected just before the cancel
    if (!result.ok) return failed("search", result.text);
    await check("search", "tavily", "Tavily");
  };

  const github = async () => {
    const signal = startSignIn("Starting GitHub sign-in…");
    const result = await signInWithGitHub(client, {
      open: openUrl,
      signal,
      code: farFromBrowser(),
      // Code and link get their own lines so a terminal never wraps the URL; yield so the
      // terminal draws them before the browser opens.
      waiting: async ({ url, user_code, verification_url }) => {
        waitForBrowser(
          url
            ? `Finish signing in with GitHub in your browser. If no page opened, go to:\n${url}`
            : `Enter this code on GitHub:\n${user_code}\nAt:\n${verification_url}\nIf your browser did not open, go to the link above.`,
        );
        await new Promise((r) => setTimeout(r, 20));
      },
      choosing: (message, url) => waitForBrowser(`${message}\n${url}`),
    });
    if (signal.aborted && !result.ok) return; // else it connected just before the cancel
    if (!result.ok) return failed("github", result.text);
    await check("github", "github", "GitHub");
  };

  const submitKey = async (provider: string, value: string, access?: GoogleAccess) => {
    if (!step) return;
    setHint([]);
    if (access) {
      busy("Saving your Google OAuth client…");
      try {
        await client.setGoogleClient(value);
      } catch (e: unknown) {
        return failed("google", reasonOf(e));
      }
      return google(access);
    }
    const name = SERVICES[provider] ?? providerName(provider);
    busy(`Checking your key with ${name}…`);
    try {
      await client.connect(provider, value); // checked with the provider before it is saved
    } catch (e: unknown) {
      return failed(step, reasonOf(e));
    }
    await check(step, provider, name);
  };

  const finish = async () => {
    if (leaving) return;
    setLeaving(true);
    try {
      await client.finishSetup();
    } catch {
      // Not remembered: setup shows again next time, which is the safe side.
    }
    onDone();
  };

  const choices = step ? choicesFor(step) : [];

  function choicesFor(id: StepId): Choice[] {
    const connect = connectChoices(id);
    if (note?.ok === true) return [{ label: "Next step", action: { kind: "next" } }, ...connect];
    const again =
      note?.ok === false && last.current
        ? [{ label: "Try again", action: last.current } satisfies Choice]
        : [];
    const skip: Choice =
      id === "model"
        ? {
            label: "Skip for now",
            description: "Enzo can't reply until a model account is connected",
            action: { kind: "skip" },
          }
        : {
            label: "Skip",
            description: "you can do it later: enzo setup",
            action: { kind: "skip" },
          };
    return [...again, ...connect, skip];
  }

  function connectChoices(id: StepId): Choice[] {
    if (id === "model") {
      const out: Choice[] = [];
      const models = modelAccounts(connections.length ? connections : []);
      if (models.some((c) => c.methods.includes("chatgpt"))) {
        out.push({
          label: "Sign in with ChatGPT",
          description: "your ChatGPT plan pays",
          action: { kind: "chatgpt" },
        });
      }
      for (const c of models) {
        if (!c.methods.includes("api_key")) continue;
        out.push({
          label: `${providerName(c.provider)} API key`,
          description: "paste a key (hidden)",
          action: { kind: "key", provider: c.provider },
        });
      }
      return out;
    }
    if (id === "search") {
      return [
        ...(tavilyCanSignIn
          ? [
              {
                label: "Sign in with Tavily",
                description: "free, in your browser",
                action: { kind: "tavily" } satisfies Action,
              },
            ]
          : []),
        { label: "Paste my Tavily key", action: { kind: "key", provider: "tavily" } },
      ];
    }
    if (id === "google") {
      return [
        {
          label: "Sign in with Google",
          description: "read, send and schedule, each after your yes",
          action: { kind: "google", access: "full" },
        },
        {
          label: "Sign in with Google, reading only",
          action: { kind: "google", access: "read" },
        },
      ];
    }
    if (id === "github") {
      return [
        ...(githubCanSignIn
          ? [
              {
                label: "Continue with GitHub",
                description: "sign in in your browser",
                action: { kind: "github" } satisfies Action,
              },
            ]
          : []),
        {
          label: "Paste my GitHub token",
          ...(githubCanSignIn ? { description: "use a personal access token instead" } : {}),
          action: { kind: "key", provider: "github" },
        },
      ];
    }
    return [
      { label: "Check again", action: { kind: "permissions" } },
      {
        label: "Open Screen Recording settings",
        action: { kind: "open", url: MAC_SETTINGS.screen },
      },
      { label: "Open Accessibility settings", action: { kind: "open", url: MAC_SETTINGS.access } },
    ];
  }

  useKeyboard((key) => {
    if (!step) {
      if (key.name === "return" || key.name === "kpenter") void finish();
      return;
    }
    if (phase.kind === "busy" && phase.signIn && key.name === "escape") {
      signingIn.current?.abort();
      setNote({ ok: null, text: "Cancelled. Nothing was changed." });
      return setPhase({ kind: "choose" });
    }
    if (phase.kind !== "choose") return;
    if (key.name === "escape") {
      // Skip the rest: straight to the tour (and the chat). Steps not visited stay unmarked.
      return setAt(steps.length);
    }
    const count = choices.length;
    if (count === 0) return;
    if (key.name === "up" || key.name === "down") {
      const delta = key.name === "up" ? -1 : 1;
      return setSelected((s) => (Math.min(s, count - 1) + delta + count) % count);
    }
    const digit = Number(key.sequence);
    if (key.sequence.length === 1 && digit >= 1 && digit <= count) {
      const picked = choices[digit - 1];
      if (picked) run(picked.action);
      return;
    }
    if (key.name === "return" || key.name === "kpenter") {
      const picked = choices[Math.min(selected, count - 1)];
      if (picked) run(picked.action);
    }
  });

  const progress = (
    // Wraps in a narrow window instead of cutting the last step's name.
    <text wrapMode="word" flexShrink={0}>
      {steps.map((s, i) => {
        const mark = marks[s];
        const sign = mark === "done" ? "✓" : mark === "skipped" ? "–" : i === at ? "●" : "○";
        const color =
          mark === "done"
            ? COLOR.ok
            : i === at
              ? COLOR.accent
              : mark === "skipped"
                ? COLOR.dim
                : COLOR.faint;
        return (
          <span key={s} fg={color}>
            {`${sign} ${STEPS[s].short}${i < steps.length - 1 ? "  " : ""}`}
          </span>
        );
      })}
    </text>
  );

  if (!step) {
    const asks = tour({
      google: marks.google === "done" || connection("google") !== undefined,
      github: marks.github === "done" || connection("github") !== undefined,
      mac: marks.mac === "done",
    });
    const noModel = !modelAccounts(connections).some((c) => c.connected);
    return (
      <box flexDirection="column" paddingLeft={2} paddingRight={2} paddingTop={1} flexGrow={1}>
        <text fg={COLOR.accent}>
          <strong>Set up Enzo</strong>
        </text>
        {progress}
        <box height={1} />
        <text>
          <strong>{noModel ? "Almost there" : "You're set up"}</strong>
        </text>
        {noModel ? (
          <text fg={COLOR.warn}>
            Enzo needs a model account to reply: connect one with /login, or run /setup again.
          </text>
        ) : null}
        <box height={1} />
        <text>Try asking Enzo:</text>
        {asks.map((a) => (
          <text key={a} fg={COLOR.accent2}>{`  • ${a}`}</text>
        ))}
        <box height={1} />
        <text>Tell Enzo once how you like answers: /about edit</text>
        <box height={1} />
        <text fg={COLOR.dim}>
          Approvals: Enzo asks before it sends, buys, deletes or changes anything.
        </text>
        <text fg={COLOR.dim}>/help lists commands · /setup runs this again any time.</text>
        <box height={1} />
        <text fg={COLOR.faint}>enter start chatting</text>
      </box>
    );
  }

  const text =
    step === "google" && googleReady
      ? GOOGLE_READY
      : step === "search" && tavilyCanSignIn
        ? SEARCH_READY
        : STEPS[step];
  const how =
    step === "github" && githubCanSignIn
      ? ["Sign in with GitHub in your browser, or paste a personal access token."]
      : text.how;
  return (
    <box flexDirection="column" paddingLeft={2} paddingRight={2} paddingTop={1} flexGrow={1}>
      <box flexDirection="row" flexShrink={0}>
        <box flexGrow={1}>
          <text fg={COLOR.accent}>
            <strong>Set up Enzo</strong>
          </text>
        </box>
        <text fg={COLOR.dim}>{`step ${at + 1} of ${steps.length}`}</text>
      </box>
      {progress}
      <scrollbox flexGrow={1} minHeight={3} marginTop={1}>
        <text>
          <strong>{text.title}</strong>
        </text>
        <text fg={COLOR.dim}>{text.why}</text>
        {how.length > 0 ? <box height={1} /> : null}
        {how.map((line) => (
          <text key={line} {...(line.startsWith("https://") ? { fg: COLOR.link } : {})}>
            {line}
          </text>
        ))}
        {hint.length > 0 ? <box height={1} /> : null}
        {hint.map((line) => (
          <text key={line} {...(line.startsWith("https://") ? { fg: COLOR.link } : {})}>
            {line}
          </text>
        ))}
        {note ? (
          <box marginTop={1} flexDirection="column">
            {note.text.split("\n").map((line, i) => (
              <text
                // biome-ignore lint/suspicious/noArrayIndexKey: lines of one note, in order
                key={i}
                fg={
                  line.startsWith("https://")
                    ? COLOR.link
                    : note.ok === true
                      ? COLOR.ok
                      : note.ok === false
                        ? COLOR.error
                        : COLOR.dim
                }
              >
                {i === 0 && note.ok !== null && !/^[✓✗] /.test(line)
                  ? `${note.ok ? "✓" : "✗"} ${line}`
                  : line}
              </text>
            ))}
          </box>
        ) : null}
      </scrollbox>
      {phase.kind === "choose" ? (
        <box flexDirection="column" flexShrink={0} marginTop={1}>
          {choices.map((c, i) => {
            const on = i === Math.min(selected, choices.length - 1);
            return (
              <box key={c.label} flexDirection="row" {...bg(on ? COLOR.selectedBg : undefined)}>
                {/* The name stays whole in a narrow window; only the description gives way (#422). */}
                <text {...fg(on ? COLOR.selectedFg : undefined)} wrapMode="none" flexShrink={0}>
                  {`${on ? "›" : " "} ${i + 1}. ${c.label}`}
                </text>
                {c.description ? (
                  <text
                    fg={on ? COLOR.selectedFg : COLOR.dim}
                    wrapMode="none"
                    flexShrink={1}
                    minWidth={0}
                  >
                    {`  ${c.description}`}
                  </text>
                ) : null}
              </box>
            );
          })}
          <text fg={COLOR.faint}>↑↓ choose · enter pick · esc skip the rest · ctrl+d quit</text>
        </box>
      ) : null}
      {phase.kind === "busy" && phase.signIn ? (
        <text fg={COLOR.faint} flexShrink={0} marginTop={1}>
          esc cancel the sign-in · ctrl+d quit
        </text>
      ) : null}
      {phase.kind === "key" ? (
        <box flexShrink={0} marginTop={1}>
          <KeyPrompt
            provider={phase.provider}
            what={phase.google ? "client ID and secret" : secretName(phase.provider)}
            onSubmit={(value) => void submitKey(phase.provider, value, phase.google)}
            onCancel={() => {
              setHint([]);
              setNote({ ok: null, text: "Cancelled. Nothing was saved." });
              setPhase({ kind: "choose" });
            }}
          />
        </box>
      ) : null}
    </box>
  );
}

/** Services by their account id, as people know them. */
const SERVICES: Record<string, string> = {
  tavily: "Tavily",
  github: "GitHub",
};

/** What the hidden prompt asks for (short: a long title does not fit the box at 80 columns). */
function secretName(provider: string): string {
  if (provider === "github") return "GitHub token";
  if (provider === "tavily") return "Tavily API key";
  return `${providerName(provider)} API key`;
}
