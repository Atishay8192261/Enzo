import { methodName, TIER_HINT } from "@enzo/chat";
import { type Brain, type Playbook, type ProviderConnection, TIERS } from "@enzo/sdk";
import { COMMAND_LIST, COMMANDS } from "./commands.ts";

/** One line of the slash-command popup (#34). */
export interface Suggestion {
  /** What the input becomes when it is chosen. */
  value: string;
  label: string;
  description: string;
  /** Choosing it runs it at once: nothing is left to type. */
  complete: boolean;
  /** A file named after "@" (ADR 0076): attached when the message is sent. */
  file?: string;
}

export interface Sources {
  connections: ProviderConnection[];
  brains: Brain[];
  /** The playbooks Enzo follows: each is a command too (ADR 0060). */
  playbooks?: Playbook[];
}

/**
 * The playbooks a line can run: loaded, and not named like one of the app's own commands (those
 * win, so `/help` is always help).
 */
export function runnable(playbooks: Playbook[] = []): Playbook[] {
  return playbooks.filter((p) => p.title !== null && !COMMANDS[`/${p.name}`]);
}

/** The line runs a playbook: "/weekly-review", or "/compare-prices running shoes". */
export function playbookRun(line: string, playbooks: Playbook[] = []): boolean {
  const name = /^\/([a-z][a-z0-9-]{1,40})(?:\s|$)/.exec(line)?.[1];
  return name !== undefined && runnable(playbooks).some((p) => p.name === name);
}

/** What the popup lists for the input so far: commands, then each command's arguments. */
export function suggest(input: string, { connections, brains, playbooks }: Sources): Suggestion[] {
  if (!input.startsWith("/") || input.includes("\n")) return [];
  const space = input.indexOf(" ");
  if (space < 0) {
    const typed = input.toLowerCase();
    const commands = COMMAND_LIST.filter((c) => c.name.startsWith(typed)).map((c) => ({
      value: c.takesArgument ? `${c.name} ` : c.name,
      label: c.usage,
      description: c.summary,
      complete: !c.takesArgument,
    }));
    // Then the playbooks: chosen, the words for this time go after the name.
    const books = runnable(playbooks)
      .filter((p) => `/${p.name}`.startsWith(typed))
      .map((p) => ({
        value: `/${p.name} `,
        label: `/${p.name} …`,
        description: `playbook: ${p.title}`,
        complete: false,
      }));
    return [...commands, ...books];
  }
  const command = input.slice(0, space);
  const typed = input
    .slice(space + 1)
    .trimStart()
    .toLowerCase();
  if (typed.includes(" ")) return []; // past the argument
  return argumentsFor(command, connections, brains)
    .filter(([arg]) => arg.toLowerCase().startsWith(typed))
    .map(([arg, description]) => ({
      value: `${command} ${arg}`,
      label: arg,
      description,
      complete: true,
    }));
}

function argumentsFor(
  command: string,
  connections: ProviderConnection[],
  brains: Brain[],
): [string, string][] {
  const connected = connections.filter((c) => c.connected);
  switch (command) {
    case "/login":
      return [
        ["chatgpt", "your ChatGPT plan pays, no key needed"],
        ...connections.map((c): [string, string] => [c.provider, loginNote(c)]),
        ...(connections.some((c) => c.methods.includes("google"))
          ? [["google read", "Gmail and Calendar, reading only"] as [string, string]]
          : []),
        ...(connections.some((c) => c.sign_in_app === "enzo")
          ? [["google own", "with your own Google setup"] as [string, string]]
          : []),
        ...(connections.some((c) => c.sign_in_app === "yours")
          ? [["google enzo", "with Enzo's sign-in, not your own setup"] as [string, string]]
          : []),
        ...(connections.some((c) => c.one_click)
          ? [["github code", "type a code at GitHub, on any computer"] as [string, string]]
          : []),
        ...(connections.some((c) => c.methods.includes("github"))
          ? [["github token", "paste a personal access token instead"] as [string, string]]
          : []),
        ...(connections.some((c) => c.methods.includes("tavily"))
          ? [["tavily key", "paste an API key instead"] as [string, string]]
          : []),
      ];
    case "/logout":
    case "/check":
      return connected.map((c) => [c.provider, accountName(c)]);
    case "/model":
      return [
        ["auto", "smart routing across your accounts"],
        ...TIERS.map((t): [string, string] => [t, `any ${t} model: ${TIER_HINT[t]}`]),
        ...brains.map((b): [string, string] => [b.name, modelNote(b)]),
      ];
    case "/copy":
      return [["code", "only the last code block"]];
    case "/details":
      return [
        ["on", "times, tokens and cost under each message"],
        ["off", "only the words"],
      ];
    default:
      return [];
  }
}

function loginNote(c: ProviderConnection): string {
  if (c.connected) return `connected · ${accountName(c)}`;
  if (c.methods.includes("github")) return "sign in with GitHub in your browser";
  if (c.methods.includes("tavily")) return "sign in with Tavily in your browser: more web searches";
  return c.models.length > 0 ? "API key" : (c.purpose ?? "API key");
}

/** An account as people know it: "ChatGPT plan (ada@example.com)", "anthropic · API key". */
export function accountName(c: ProviderConnection): string {
  if (c.method === "chatgpt") return `ChatGPT plan${c.label ? ` (${c.label})` : ""}`;
  if (c.method === "google") return `Google${c.label ? ` (${c.label})` : ""}`;
  if (c.method === "github") return `GitHub${c.label ? ` (${c.label})` : ""}`;
  return `${c.provider} · ${methodName(c.method)}`;
}

function modelNote(b: Brain): string {
  const star = b.recommended ? "★ " : "";
  return b.available
    ? `${star}${b.tier} · ${b.model}`
    : `${star}${b.tier} · needs /login ${b.provider}`;
}
