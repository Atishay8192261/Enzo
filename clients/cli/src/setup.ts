/**
 * The guided first run (decision 2026-12-03, ADR 0048): what each step says and asks, in plain
 * words. The screen that runs it is `Setup.tsx`; the account flows are the ones /login uses.
 */
import type { ProviderConnection, TelegramStatus } from "@enzo/sdk";

export type StepId = "model" | "search" | "google" | "github" | "telegram" | "mac";

export interface StepText {
  /** In the progress line. */
  short: string;
  title: string;
  /** One line: why it is worth it. */
  why: string;
  /** What to do first, one instruction per line; a link a user must open is a line of its own. */
  how: string[];
  /** After a check failed: what to fix. */
  fix: string;
}

export const STEPS: Record<StepId, StepText> = {
  model: {
    short: "Model",
    title: "Your model account",
    why: "Enzo thinks with your own model account: your ChatGPT plan or your key pays, and Enzo ships no model.",
    how: [],
    fix: "Check that you copied the whole key from the provider's page, then try again.",
  },
  search: {
    short: "Search",
    title: "Web search (optional)",
    why: "Enzo searches the web without a key, but keyless searches run out fast. A free Tavily key raises the limit.",
    how: [
      "1. Sign up for free and copy your API key (it starts with tvly-):",
      "https://app.tavily.com",
    ],
    fix: "Copy the whole key again from app.tavily.com (API Keys), then try again.",
  },
  google: {
    short: "Google",
    title: "Gmail and Google Calendar (optional)",
    why: "Enzo reads your email and calendar, and sends or changes things only after your yes. Google needs your own sign-in app first: about 10 minutes, once.",
    how: [
      "1. Open Google Cloud and create a project named Enzo:",
      "https://console.cloud.google.com/projectcreate",
      "2. APIs & Services → Library: enable Gmail API, Google Calendar API, Gmail MCP and Calendar MCP.",
      "3. Google Auth platform → Branding: app name Enzo, your email. Audience: External, and add your own address under Test users.",
      "4. Clients → Create client → Application type: Desktop app, name Enzo → Download JSON.",
      "5. Recommended: Audience → Publish app. In Testing, Google signs you out every 7 days.",
    ],
    fix: "If Google says an API is not enabled, enable it with the link it gave, then try again.",
  },
  github: {
    short: "GitHub",
    title: "GitHub (optional)",
    why: "Enzo reads your repositories' issues, pull requests and CI, and acts on them only after your yes.",
    how: [
      "1. Make a fine-grained token:",
      "https://github.com/settings/personal-access-tokens/new",
      "2. Repository access: only the repositories Enzo should use.",
      "3. Permissions: Contents, Pull requests and Issues: Read and write. Actions and Commit statuses: Read.",
      "4. Generate the token and copy it.",
    ],
    fix: "Make sure you copied the whole token and it has not expired, then try again.",
  },
  telegram: {
    short: "Telegram",
    title: "Telegram (optional)",
    why: "Talk to Enzo from your phone through your own Telegram bot. It answers you and no one else.",
    how: [
      "1. In Telegram, open @BotFather:",
      "https://t.me/BotFather",
      "2. Send /newbot, pick a name, then a username that ends in bot.",
      "3. Copy the token BotFather sends you.",
    ],
    fix: "Copy the whole token again from @BotFather (/mybots → your bot → API Token), then try again.",
  },
  mac: {
    short: "Mac",
    title: "Let Enzo use your Mac's apps (optional)",
    why: "With your yes for each task, Enzo can click and type in your Mac's apps. macOS asks you to allow that once.",
    how: [
      "1. System Settings → Privacy & Security → Screen & System Audio Recording: turn on the app you run Enzo in (Terminal, iTerm…).",
      "2. System Settings → Privacy & Security → Accessibility: turn on the same app.",
      "3. macOS applies it once Enzo restarts: quit Enzo, run enzo stop, then enzo setup to check.",
    ],
    fix: "If you just turned them on: quit Enzo, run enzo stop, then enzo setup again to check.",
  },
};

/** The steps, in order; the Mac step only where it applies. */
export function stepsFor(mac: boolean): StepId[] {
  const all: StepId[] = ["model", "search", "google", "github", "telegram", "mac"];
  return mac ? all : all.filter((s) => s !== "mac");
}

/** System Settings panes for the Mac step (opened with `open`, like a link). */
export const MAC_SETTINGS = {
  screen: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
  access: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
};

/** Model providers by their account id: the name people know, and where to make a key. */
const MODEL_PROVIDERS: Record<string, { name: string; keys: string }> = {
  anthropic: { name: "Claude", keys: "https://platform.claude.com/settings/keys" },
  openai: { name: "OpenAI", keys: "https://platform.openai.com/api-keys" },
  xai: { name: "Grok (xAI)", keys: "https://console.x.ai" },
  moonshot: { name: "Kimi (Moonshot)", keys: "https://platform.kimi.ai/console/api-keys" },
};

/** Accounts that give Enzo models (services unlock tools instead). */
export function modelAccounts(all: ProviderConnection[]): ProviderConnection[] {
  return all.filter((c) => c.models.length > 0);
}

/** A model provider's name for people, e.g. "Claude" for anthropic. */
export function providerName(provider: string): string {
  return MODEL_PROVIDERS[provider]?.name ?? provider;
}

/** Where to make an API key for this provider, if Enzo knows. */
export function keyPage(provider: string): string | null {
  return MODEL_PROVIDERS[provider]?.keys ?? null;
}

/** How an account is connected, for the ✓ line: "ChatGPT plan (ada@example.com)". */
export function connectedAs(c: ProviderConnection): string {
  const how = c.method === "chatgpt" ? "ChatGPT plan" : `${providerName(c.provider)} key`;
  return c.label ? `${how} (${c.label})` : how;
}

/** The six-digit code from the bot's message, typed alone or as the whole /telegram pair line. */
export function pairingCode(typed: string): string | null {
  const last = typed.trim().split(/\s+/).at(-1) ?? "";
  return /^\d{6}$/.test(last) ? last : null;
}

/** What was set up, for the tour at the end. */
export interface SetUp {
  model: boolean;
  google: boolean;
  github: boolean;
  telegram: TelegramStatus | null;
  mac: boolean;
}

/** The 30-second tour: up to six things to ask, the ones for what was connected first. */
export function tour(done: SetUp): string[] {
  const asks: string[] = [];
  if (done.google) {
    asks.push("What needs a reply in my inbox today?", "What's on my calendar tomorrow?");
  }
  if (done.github) asks.push("Are my open pull requests passing CI?");
  if (done.telegram?.paired) {
    asks.push("Every weekday at 8, send me my day's plan on Telegram.");
  }
  if (done.mac) asks.push("Open Notes and start a shopping list for the weekend.");
  asks.push(
    "Remember that I prefer window seats and vegetarian food.",
    "Remind me tomorrow at 9 to call the bank.",
    "Compare the three best-rated electric kettles under $50.",
    "Make a one-page PDF with my packing list for a beach trip.",
  );
  return asks.slice(0, 6);
}
