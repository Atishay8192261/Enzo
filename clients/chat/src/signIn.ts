import { GatewayError, GatewayUnreachableError } from "@enzo/sdk";
import { reasonOf } from "./present.ts";

/** How a sign-in in the browser stands, as the gateway says it. */
interface Attempt {
  status: "pending" | "connected" | "failed";
  message: string | null;
}

export interface WaitOptions {
  /** Aborted: the user changed their mind. The sign-in ends in Enzo too, not only on screen. */
  signal?: AbortSignal;
  pollMs?: number;
  timeoutMs?: number;
  sleep?(ms: number): Promise<void>;
}

export interface Waiting<A extends Attempt> {
  /** Whose sign-in, for the words: "ChatGPT". Left out: "The sign-in was cancelled." */
  who?: string;
  /** How to start again: "Start again: /login chatgpt". */
  again: string;
  /** Ask the gateway how it stands. */
  look(): Promise<A>;
  /** End it in the gateway: the page left open in the browser then connects nothing. */
  cancel?(): Promise<A | undefined>;
  /** Wait once before the first look (GitHub says how often it may be asked). */
  waitFirst?: boolean;
}

export type Waited<A extends Attempt> =
  | { ok: true; attempt: A }
  | { ok: false; text: string; cancelled?: true };

/** How long Enzo may be out of reach (it restarts) before the wait ends. */
const OUT_OF_REACH_MS = 60_000;

/** Waits `ms`, or until the signal is aborted. */
export function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve();
    const end = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", end);
      resolve();
    };
    const timer = setTimeout(end, ms);
    signal?.addEventListener("abort", end, { once: true });
  });
}

/**
 * Waits while the user signs in on a page in their browser, whichever service it is: until the
 * gateway says how it ended, the user cancels, or the time is up. Enzo restarting in the middle
 * is waited out. Never throws: the result says what happened in plain words.
 */
export async function waitForSignIn<A extends Attempt>(
  to: Waiting<A>,
  options: WaitOptions,
): Promise<Waited<A>> {
  const { signal, pollMs = 1000 } = options;
  const sleep = options.sleep ?? ((ms: number) => pause(ms, signal));
  const name = to.who ? `${to.who} sign-in` : "sign-in";
  const deadline = Date.now() + (options.timeoutMs ?? 10 * 60_000);
  let lost: number | null = null;
  let first = true;
  while (Date.now() < deadline) {
    if (signal?.aborted) return cancelled(to);
    if (!first || to.waitFirst) await sleep(pollMs);
    first = false;
    if (signal?.aborted) return cancelled(to);
    try {
      const attempt = await to.look();
      lost = null;
      if (attempt.status === "connected") return { ok: true, attempt };
      if (attempt.status === "failed") {
        return {
          ok: false,
          text: attempt.message ?? (to.who ? `${name} failed.` : "The sign-in failed."),
        };
      }
    } catch (e: unknown) {
      if (e instanceof GatewayError && e.status === 404) {
        return { ok: false, text: `That ${name} expired. ${to.again}` };
      }
      if (!(e instanceof GatewayUnreachableError)) return { ok: false, text: reasonOf(e) };
      lost ??= Date.now();
      if (Date.now() - lost > OUT_OF_REACH_MS) {
        return { ok: false, text: `Enzo stopped answering during the sign-in. ${to.again}` };
      }
    }
  }
  return { ok: false, text: `The ${name} timed out. ${to.again}` };
}

async function cancelled<A extends Attempt>(to: Waiting<A>): Promise<Waited<A>> {
  const text = to.who ? `${to.who} sign-in cancelled.` : "The sign-in was cancelled.";
  try {
    const attempt = await to.cancel?.();
    // It ended just before the cancel: say what is true now.
    if (attempt?.status === "connected") return { ok: true, attempt };
  } catch (e: unknown) {
    // Already gone in the gateway is as good as cancelled.
    if (!(e instanceof GatewayError && e.status === 404)) {
      return {
        ok: false,
        cancelled: true,
        text: `${text} Enzo didn't answer, so close its page in your browser too.`,
      };
    }
  }
  return { ok: false, cancelled: true, text };
}
