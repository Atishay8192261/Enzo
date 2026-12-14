import {
  type FeedClient,
  feedPlace,
  feedText,
  type GoalsClient,
  type IdeasClient,
} from "@enzo/chat";
import type {
  BriefNow,
  FeedItem,
  GatewayClient,
  Goal,
  Idea,
  LibraryItem,
  Scheduled,
} from "@enzo/sdk";
import { type ReactNode, useEffect, useState } from "react";
import { ago } from "./Feed.tsx";
import { Markdown } from "./Markdown.tsx";

export type HomeClient = Pick<FeedClient, "feed"> &
  GoalsClient &
  Pick<IdeasClient, "ideas"> &
  Pick<GatewayClient, "brief" | "scheduled" | "library">;

/** What the front page shows: each part loads on its own; a part that fails stays out. */
interface Day {
  brief?: BriefNow;
  feed?: FeedItem[];
  coming?: Scheduled[];
  goals?: Goal[];
  ideas?: Idea[];
  files?: LibraryItem[];
}

/** "Monday, December 7", in the browser's own language. */
export function dateLine(now = new Date()): string {
  return now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

/**
 * The front page of an empty chat (ADR 0067 #11): the day as Enzo sees it — the brief, what
 * waits for the user, what Enzo did meanwhile, what comes next and what is on their desk. The
 * composer below is the ask line. Nothing here calls a model.
 */
export function FrontPage({
  client,
  onOpenChat,
  onWrite,
}: {
  client: HomeClient;
  onOpenChat: (id: string) => void;
  /** Puts words in the message box, to read and send. */
  onWrite: (text: string) => void;
}) {
  const [day, setDay] = useState<Day>({});
  useEffect(() => {
    let live = true;
    const load = <K extends keyof Day>(key: K, get: () => Promise<Day[K]>) =>
      // A client without the call (an older gateway) or a failed call: the part stays out.
      Promise.resolve()
        .then(get)
        .then(
          (value) => live && setDay((d) => ({ ...d, [key]: value })),
          () => {},
        );
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    void load("brief", () => client.brief(zone));
    void load("feed", async () => (await client.feed(12)).items);
    void load("coming", async () => (await client.scheduled()).slice(0, 4));
    void load("goals", async () => (await client.goals()).goals.slice(0, 3));
    void load("ideas", async () => (await client.ideas()).slice(0, 3));
    void load("files", async () => (await client.library()).items.slice(0, 3));
    return () => {
      live = false;
    };
  }, [client]);

  const waiting = day.feed?.filter((i) => i.needs_you) ?? [];
  const away = day.feed?.filter((i) => !i.needs_you).slice(0, 4) ?? [];
  const desk = (day.goals?.length ?? 0) + (day.ideas?.length ?? 0) + (day.files?.length ?? 0);

  return (
    <div className="front">
      {day.brief && (
        <Story label="Your brief" wide>
          <h3 className="lead">{day.brief.headline}</h3>
          <Markdown text={day.brief.text} />
        </Story>
      )}
      {waiting.length > 0 && (
        <Story label="Waiting on you" tone="warn">
          <ul>
            {waiting.map((item) => (
              <FeedRow key={`${item.at}${item.text}`} item={item} onOpen={onOpenChat} />
            ))}
          </ul>
        </Story>
      )}
      {away.length > 0 && (
        <Story label="While you were away">
          <ul>
            {away.map((item) => (
              <FeedRow key={`${item.at}${item.text}`} item={item} onOpen={onOpenChat} />
            ))}
          </ul>
        </Story>
      )}
      {day.coming && day.coming.length > 0 && (
        <Story label="Coming up">
          <ul>
            {day.coming.map((s) => (
              <li key={s.id}>
                <span className="when">{s.next ?? s.schedule}</span>
                <span>{s.text}</span>
              </li>
            ))}
          </ul>
        </Story>
      )}
      {desk > 0 && (
        <Story label="On your desk">
          <ul>
            {day.goals?.map((g) => (
              <li key={`g${g.id}`}>
                <span className="when">Goal</span>
                <span>
                  {g.title}
                  {g.steps.length > 0 && (
                    <small className="muted">
                      {" "}
                      · {g.steps.filter((s) => s.done).length} of {g.steps.length} steps
                    </small>
                  )}
                  {g.due && <small className="muted"> · by {g.due}</small>}
                </span>
              </li>
            ))}
            {day.ideas?.map((idea) => (
              <li key={`i${idea.id}`}>
                <span className="when">Idea</span>
                <button type="button" className="link" onClick={() => onWrite(idea.text)}>
                  {idea.text}
                </button>
              </li>
            ))}
            {day.files?.map((f) => (
              <li key={`f${f.id}`}>
                <span className="when">File</span>
                <span>
                  {f.title} <small className="muted">· {ago(f.updated_at)}</small>
                </span>
              </li>
            ))}
          </ul>
        </Story>
      )}
    </div>
  );
}

function Story({
  label,
  tone,
  wide,
  children,
}: {
  label: string;
  tone?: "warn";
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <section
      className={["story", tone, wide && "wide"].filter(Boolean).join(" ")}
      aria-label={label}
    >
      <p className="label">{label}</p>
      {children}
    </section>
  );
}

function FeedRow({ item, onOpen }: { item: FeedItem; onOpen: (id: string) => void }) {
  return (
    <li>
      <span className="when">{ago(item.at)}</span>
      <span>
        <button type="button" className="link" onClick={() => onOpen(item.conversation_id)}>
          {feedText(item)}
        </button>{" "}
        <small className="muted">{feedPlace(item)}</small>
      </span>
    </li>
  );
}
