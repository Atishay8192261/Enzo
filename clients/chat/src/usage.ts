import type { ContextUse, DailyLimit, GatewayClient, Spend, Spending, Usage } from "@enzo/sdk";
import type { ChatItem } from "./chat.ts";
import { dollarWords } from "./present.ts";

/** Token counts people can read: 812, 1,388, 12.3k, 1.2M. */
export function formatTokens(n: number): string {
  if (n < 10_000) return n.toLocaleString("en-US");
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 100_000 ? 1 : 0)}k`;
  return `${(n / 1_000_000).toFixed(1)}M`;
}

/** A duration: 850ms, 3.4s, 2m 05s. */
export function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
}

/** Money for the chat: $0.0021, $0.42. */
export function formatMoney(usd: number): string {
  return `$${usd < 0.01 ? usd.toFixed(4) : usd.toFixed(2)}`;
}

/**
 * Who paid, in words: "$0.0021", "ChatGPT plan (≈ $0.40 on an API key)", "$0.01 + ChatGPT plan",
 * "cost unknown". On the plan, the estimate teaches what heavy tasks cost (#92).
 */
export function formatSpend(usage: Usage): string {
  const estimate = usage.plan_estimate_usd;
  const onKey = estimate ? ` (≈ ${formatMoney(estimate)} on an API key)` : "";
  const plan = usage.plan ? `ChatGPT plan${onKey}` : "";
  if (usage.cost_usd === null) return plan ? `${plan} + cost unknown` : "cost unknown";
  if (usage.cost_usd === 0) return plan || (usage.calls > 0 ? "no charge" : "");
  return plan ? `${formatMoney(usage.cost_usd)} + ${plan}` : formatMoney(usage.cost_usd);
}

/** The time of day a message was sent, as the user's clock shows it: "14:02". */
export function formatClock(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/**
 * The facts under a reply (#49), one short part each:
 * model · first word 1.1s · 3.4s · 1,388 in · 81 out · $0.0021
 * A reopened chat has no first word or waiting time, only the models' own time.
 */
export function describeStats(item: ChatItem): string[] {
  const stats = item.stats;
  // No model was asked (nothing connected, or stopped first): there is nothing to report.
  if (!stats || stats.usage.calls === 0) return [];
  const u = stats.usage;
  const parts: string[] = [];
  const model = u.models.at(-1) ?? item.by;
  if (model) parts.push(model);
  if (stats.firstWordMs !== undefined)
    parts.push(`first word ${formatDuration(stats.firstWordMs)}`);
  if (stats.totalMs !== undefined) parts.push(formatDuration(stats.totalMs));
  else if (u.model_ms > 0) parts.push(`${formatDuration(u.model_ms)} model time`);
  if (u.calls > 0) {
    parts.push(`${formatTokens(u.input_tokens)} in · ${formatTokens(u.output_tokens)} out`);
    if (u.cached_input_tokens > 0) parts.push(`${formatTokens(u.cached_input_tokens)} cached`);
  }
  const spend = formatSpend(u);
  if (spend) parts.push(spend);
  return parts;
}

const FALLBACK_REASONS: Record<string, string> = {
  rate_limit: "rate limit",
  server_error: "server error",
  timeout: "timeout",
  connection: "connection failed",
  auth: "its key or sign-in was refused",
  bad_request: "it refused the request",
  unsupported: "it cannot do this",
};

/**
 * The quiet line under a reply a fallback brain answered (spec §1.3.4 rule 4), so it is never
 * passed off as the first choice: "Answered by B — A was unavailable (rate limit)." Null when
 * the first choice answered.
 */
export function fallbackWords(usage: Usage | undefined): string | null {
  const f = usage?.fallback;
  if (!f) return null;
  const why = FALLBACK_REASONS[f.reason] ?? f.reason.replaceAll("_", " ");
  return `Answered by ${f.answered} — ${f.failed} was unavailable (${why}).`;
}

/** A chat's totals in one line: "12.3k tokens · $0.04" (nothing before the first reply). */
export function describeTotals(u: Usage): string {
  if (u.calls === 0) return "";
  const tokens = `${formatTokens(u.input_tokens + u.output_tokens)} tokens`;
  const spend = formatSpend(u);
  return spend ? `${tokens} · ${spend}` : tokens;
}

/** The meter (EZ-12): "context 38%", of what fits before older messages are summarized. */
export function contextShort(c: ContextUse): string {
  return `context ${c.percent}%`;
}

/** How full a chat is, part by part, one line each (`/context`, the web meter's details). */
export function contextLines(c: ContextUse): string[] {
  const lines = [
    `${formatTokens(c.tokens)} of ${formatTokens(c.compact_at)} tokens (${c.percent}%) on ${c.brain}`,
    `Instructions and tools: ${formatTokens(c.instructions)}`,
    `Memory and notes: ${formatTokens(c.recalled)}`,
    `Chat so far: ${formatTokens(c.chat)}`,
  ];
  if (c.summary > 0) lines.push(`Summary of older messages: ${formatTokens(c.summary)}`);
  // Above 100% a summary is made only when it frees enough room (most of a new chat is
  // instructions and tools), so this never promises one.
  lines.push("From 100%, older messages are summarized before a reply, when that frees room.");
  return lines;
}

/** What Enzo spent across every chat (`GET /usage`). */
export type SpendingClient = Pick<GatewayClient, "spending"> &
  Partial<Pick<GatewayClient, "dailyLimit" | "setDailyLimit">>;

/** The daily limit in words, the same in both apps (ADR 0125). */
export function dailyLimitWords(l: DailyLimit): string {
  if (l.daily_usd === null) return "No daily limit. Enzo spends without asking.";
  const more = (l.today_usd ?? 0) > l.daily_usd ? `, $${l.today_usd?.toFixed(2)} today` : "";
  return `Daily limit: $${l.daily_usd.toFixed(2)}${more}. Then Enzo pauses and asks you. A ChatGPT sign-in has no price per call, so it doesn't count.`;
}

/** What the user typed as a limit: dollars from 0 to 1000, null for "off". */
export function typedLimit(text: string): number | null | undefined {
  const typed = text.trim().toLowerCase().replace(/^\$/, "");
  if (typed === "off") return null;
  const dollars = Number(typed);
  return typed && Number.isFinite(dollars) && dollars >= 0 && dollars <= 1000 ? dollars : undefined;
}

/** A chat in the spending view, by name: a deleted or temporary chat is never named. The
 * deleted ones come as one row, and so do the temporary ones. How many chats were deleted is
 * not known (those deleted for good kept no chat), so only the temporary ones are counted. */
export function spentChatName(c: Spending["top_chats"][number]): string {
  if (c.deleted) return c.chats > 1 ? "Deleted chats" : "A deleted chat";
  if (c.temporary) return c.chats > 1 ? `${c.chats} temporary chats` : "A temporary chat";
  return c.title ?? "Untitled chat";
}

/** What some calls cost, in words (`GET /usage`): "$1.20", "$0.40 · 3 calls with no known
 * price", "18 calls on your ChatGPT plan (≈$0.90 on a key)", "… (≈$0.139 on a key, not counting 203
 * with no estimate)". An unknown price is never $0. */
export function spendWords(s: Spend): string {
  if (s.calls === 0) return "nothing yet";
  const parts: string[] = [];
  const keyed = s.calls - s.plan_calls - s.unpriced;
  if (keyed > 0) parts.push(money(s.cost_usd));
  if (s.unpriced > 0)
    parts.push(`${s.unpriced} ${s.unpriced === 1 ? "call" : "calls"} with no known price`);
  if (s.plan_calls > 0) {
    const on = `${s.plan_calls} ${s.plan_calls === 1 ? "call" : "calls"} on your ChatGPT plan`;
    // Calls with no estimate are named, so the estimate never reads as the whole plan's (§1.3.5).
    const missing =
      s.plan_unestimated > 0 ? `, not counting ${s.plan_unestimated} with no estimate` : "";
    parts.push(
      s.plan_estimate_usd > 0 ? `${on} (${estimate(s.plan_estimate_usd)} on a key${missing})` : on,
    );
  }
  return parts.join(" · ");
}

/** Below what tenths of a cent can show, a charge still reads as one, never as $0.00. */
const TINY = 0.0005;

function money(usd: number): string {
  return usd > 0 && usd < TINY ? "under $0.001" : dollarWords(usd);
}

function estimate(usd: number): string {
  return usd < TINY ? "under $0.001" : `≈${dollarWords(usd)}`;
}

/** Tokens in and out together, for a spend line: "34.1k tokens". */
export function spendTokens(s: Spend): string {
  return `${formatTokens(s.input_tokens + s.output_tokens)} tokens`;
}

/** "Sat 5 Dec" for an ISO day (YYYY-MM-DD), read as that calendar day wherever this runs. */
export function dayWords(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const at = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1));
  const weekday = at.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
  const month = at.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" });
  return `${weekday} ${at.getUTCDate()} ${month}`;
}

/** The user's time zone, so days end at their own midnight. */
export function localZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return undefined;
  }
}
