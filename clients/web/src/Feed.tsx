import { type FeedClient, feedPlace, feedText } from "@enzo/chat";
import type { FeedItem } from "@enzo/sdk";
import { useEffect, useState } from "react";

/** "5 min ago", "2 h ago", "yesterday", "3 days ago". */
export function ago(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

/**
 * The feed (spec §10.1): what Enzo did on its own in every chat, newest first — reminders,
 * scheduled reports, watches, and how helpers and workflow runs ended. Opening it marks it seen;
 * picking an item opens the chat it arrived in.
 */
export function Feed({
  client,
  onOpen,
  onSeen,
}: {
  client: FeedClient;
  onOpen: (conversationId: string) => void;
  onSeen: (unread: number) => void;
}) {
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const feed = await client.feed();
        if (!live) return;
        setItems(feed.items);
        const [newest] = feed.items;
        if (newest) onSeen((await client.feedSeen(newest.at)).unread);
      } catch (e: unknown) {
        if (live) setError(`Couldn't load the feed: ${e instanceof Error ? e.message : e}`);
      }
    })();
    return () => {
      live = false;
    };
  }, [client, onSeen]);

  return (
    <div className="feed">
      <h2>Feed</h2>
      {error && <p role="alert">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && (
        <p className="muted">
          Nothing yet. Reminders, scheduled reports, watches and helpers' results show up here.
        </p>
      )}
      <ul className="feed-items">
        {items?.map((item, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: items have no id; the list is read once
          <li key={i} className={`feed-item${item.new ? " new" : ""}`}>
            <button type="button" onClick={() => onOpen(item.conversation_id)}>
              <span className="feed-text">{feedText(item)}</span>
              <small>
                {feedPlace(item)} · {ago(item.at)}
                {item.new && <span className="pill open">New</span>}
                {item.needs_you && <span className="pill waiting">Needs your OK</span>}
              </small>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
