/**
 * The feed (spec §10.1): what Enzo did on its own in every chat, newest first. Reminders and
 * task reports read as they do in their chat; a helper's or a run's line is already whole.
 */
import type { FeedItem, GatewayClient, RunOutcome } from "@enzo/sdk";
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
