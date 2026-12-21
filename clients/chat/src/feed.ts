/**
 * The feed (spec §10.1): what Enzo did on its own in every chat, newest first. Reminders and
 * task reports read as they do in their chat; a helper's or a run's line is already whole.
 */
import type { FeedItem, GatewayClient, PhonePings, QuietHours, RunOutcome } from "@enzo/sdk";
import { noticeText } from "./chat.ts";
import { reasonOf } from "./present.ts";

/** The feed, and the live events that say when to count what is new again. */
export type FeedClient = Pick<GatewayClient, "feed" | "feedSeen" | "events">;

/** One item in plain words, the same as the chat it arrived in says it. */
export function feedText(item: FeedItem): string {
  if (item.kind === "helper" || item.kind === "workflow") return item.text;
  const words = noticeText({
    kind: item.kind,
    task: item.task,
    text: item.text,
    late: item.late,
    due: item.due ?? "",
    outcome: item.outcome as RunOutcome,
  });
  return words ?? item.text; // the gateway leaves quiet runs out
}

/** Where it arrived: "in “Groceries”". */
export function feedPlace(item: FeedItem): string {
  return `in “${item.chat_title ?? "Untitled chat"}”`;
}

/** "3 new", or nothing when there is nothing new. */
export function unreadWords(unread: number): string | null {
  return unread > 0 ? `${unread} new` : null;
}

/** Quiet hours (ADR 0071) and nudge controls (ADR 0095): see, set, turn off. */
export type QuietClient = Pick<
  GatewayClient,
  | "quiet"
  | "setQuiet"
  | "setQuietDays"
  | "setQuietFeedOnly"
  | "quietOff"
  | "phone"
  | "phoneOn"
  | "phoneOff"
  | "phoneTest"
>;

/** The days of the week, as the gateway names them (week order). */
export const QUIET_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;

/** The kinds of report that can be Feed only, with what each is (same order as the gateway's). */
export const QUIET_KINDS = [
  { name: "brief", words: "Your daily brief" },
  { name: "watch", words: "Watch reports" },
  { name: "email", words: "Emails you sent to Enzo" },
  { name: "helper", words: "Helper results" },
  { name: "workflow", words: "Workflow results" },
  { name: "task", words: "Scheduled task reports" },
] as const;

/** `names` as they come in `order`, once each: what the gateway stores. */
export function inOrder(order: readonly string[], names: readonly string[]): string[] {
  return order.filter((name) => names.includes(name));
}

/** Quiet hours, quiet days and Feed-only kinds in plain sentences, the same on every surface. */
export function quietWords(q: QuietHours): string {
  const days = q.days.length > 0 ? `on ${q.days.join(", ")}` : null;
  const when = q.start && q.end ? [`${q.start}-${q.end}`, days] : [days];
  const quiet = when.filter((part) => part).join(" and ");
  const feedOnly =
    q.feed_only.length > 0
      ? `\nFeed only (never a notification, any hour): ${q.feed_only.join(", ")}.`
      : "";
  if (!quiet) return `No quiet hours: Enzo's reports notify at any time.${feedOnly}`;
  const waiting = q.held > 0 ? ` ${q.held} waiting for the morning.` : "";
  return `Quiet ${quiet}: Enzo's reports go to the Feed without a notification, then one note when it ends. Reminders still notify.${waiting}${feedOnly}`;
}

/** Phone pings in plain words, the same on every surface (ADR 0083): how to subscribe while on. */
export function phoneWords(p: PhonePings): string {
  if (!p.on || !p.topic) {
    return "Phone pings are off. /phone on sends pings with no content to the ntfy app on your phone (/phone on <server> uses your own ntfy server).";
  }
  return [
    `Phone pings are on, through ${p.server}.`,
    `On your phone: install the ntfy app and subscribe to this topic (keep it secret: anyone with it can read the pings): ${p.topic}`,
    `Or open ${p.subscribe}`,
    "A ping says only “Enzo has a reminder”, “An approval is waiting” or “Enzo has an update”: open Enzo to see what. /phone test sends one now; /phone off stops them.",
  ].join("\n");
}

/** "22:00-07:30" (or "22-7:30") into its two ends, 24-hour times; null if not that shape. */
export function quietRange(text: string): [string, string] | null {
  const found = /^\s*(\d{1,2}(?::\d{2})?)\s*-\s*(\d{1,2}(?::\d{2})?)\s*$/.exec(text);
  if (!found) return null;
  const clock = (t: string) => (t.includes(":") ? t : `${t}:00`);
  return [clock(found[1] as string), clock(found[2] as string)];
}

const KIND_NAMES = QUIET_KINDS.map((k) => k.name);
const QUIET_USAGE = `Usage: /quiet 22:00-07:30, /quiet days sat,sun, /quiet weekends, /quiet days none, /quiet feed-only <kind>, /quiet notify <kind>, or /quiet off. Kinds: ${KIND_NAMES.join(", ")}.`;

/** What `/quiet <arg>` does and says, for every surface that types it (ADR 0095). */
export async function quietCommand(
  client: Pick<
    GatewayClient,
    "quiet" | "setQuiet" | "setQuietDays" | "setQuietFeedOnly" | "quietOff"
  >,
  arg: string,
): Promise<{ text: string; error?: true }> {
  const words = arg.trim().toLowerCase();
  const fail = (text: string) => ({ text, error: true as const });
  try {
    if (!words) return { text: quietWords(await client.quiet()) };
    if (words === "off") {
      await client.quietOff();
      return {
        text: "Quiet hours are off, with the quiet days and Feed-only kinds: Enzo's reports notify at any time.",
      };
    }
    if (words === "weekends")
      return { text: quietWords(await client.setQuietDays(["sat", "sun"])) };
    const [head = "", ...rest] = words.split(/[\s,]+/).filter(Boolean);
    if (head === "days" && rest.length > 0) {
      const days = rest.length === 1 && rest[0] === "none" ? [] : rest;
      return { text: quietWords(await client.setQuietDays(days)) };
    }
    if ((head === "feed-only" || head === "notify") && rest.length === 1) {
      const kind = rest[0] as string;
      if (!KIND_NAMES.includes(kind as never)) {
        return fail(
          `“${kind}” is not a kind of report: use ${KIND_NAMES.slice(0, -1).join(", ")} or ${KIND_NAMES.at(-1)}.`,
        );
      }
      const now = (await client.quiet()).feed_only.filter((k) => k !== kind);
      const kinds = inOrder(KIND_NAMES, head === "feed-only" ? [...now, kind] : now);
      return { text: quietWords(await client.setQuietFeedOnly(kinds)) };
    }
    const range = quietRange(arg);
    if (!range) return fail(QUIET_USAGE);
    return { text: quietWords(await client.setQuiet(...range)) };
  } catch (e) {
    return fail(reasonOf(e));
  }
}
