/**
 * The feed (spec §10.1): what Enzo did on its own in every chat, newest first. Reminders and
 * task reports read as they do in their chat; a helper's or a run's line is already whole.
 */
import type { FeedItem, GatewayClient, PhonePings, QuietHours, RunOutcome } from "@enzo/sdk";
import { noticeText } from "./chat.ts";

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

/** Quiet hours (ADR 0071): see, set, turn off. */
export type QuietClient = Pick<
  GatewayClient,
  "quiet" | "setQuiet" | "quietOff" | "phone" | "phoneOn" | "phoneOff" | "phoneTest"
>;

/** Quiet hours in one plain sentence, the same on every surface. */
export function quietWords(q: QuietHours): string {
  if (!q.start || !q.end) return "No quiet hours: Enzo's reports notify at any time.";
  const waiting = q.held > 0 ? ` ${q.held} waiting for the morning.` : "";
  return `Quiet ${q.start}-${q.end}: Enzo's reports go to the Feed without a notification, then one note when it ends. Reminders still notify.${waiting}`;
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
