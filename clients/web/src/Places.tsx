import type {
  ApprovalsClient,
  FeedClient,
  FilesClient,
  GoalsClient,
  IdeasClient,
  LibraryClient,
  RunningClient,
} from "@enzo/chat";
import type { ChatSearch, ChatSummary } from "@enzo/sdk";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { SessionApprovals } from "./Approval.tsx";
import { Feed } from "./Feed.tsx";
import { Goals } from "./Goals.tsx";
import { FrontPage, type HomeClient } from "./Home.tsx";
import { Ideas } from "./Ideas.tsx";
import { Library } from "./Library.tsx";
import { RunningNow } from "./Running.tsx";
import { Icon } from "./Shell.tsx";
import { type ChatActions, ChatRow, SEARCH_MOST, since, useChatSearch } from "./Workbench.tsx";

export type HomeCardsClient = HomeClient &
  ApprovalsClient &
  RunningClient &
  FeedClient &
  IdeasClient &
  GoalsClient &
  FilesClient &
  LibraryClient;

/** One card of Home: frosted glass, its own part of the day. */
function Card({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="hcard" aria-label={label}>
      {children}
    </section>
  );
}

/**
 * Home: what Enzo wants the user to see now, as cards: the front page, what waits for an
 * answer, what is running, what arrived, the ideas and the goals. The parts are the ones the
 * panels used to hold; the cards only frame them (ADR 0100).
 */
export function HomeCards({
  client,
  chat,
  waiting,
  version,
  desk,
  unread,
  onSeen,
  onOpenChat,
  onWrite,
  onStartIdea,
  onIdeasChange,
  onShowWaiting,
}: {
  client: HomeCardsClient;
  chat: string | null;
  /** Approval cards open in this chat. */
  waiting: number;
  /** The chat's items: a new list whenever they change (see `SessionApprovals`). */
  version: unknown;
  /** Changes when the front page should read everything again. */
  desk: number;
  unread: number;
  onSeen: (unread: number) => void;
  onOpenChat: (id: string) => void;
  onWrite: (text: string) => void;
  onStartIdea: (text: string) => Promise<boolean>;
  onIdeasChange: () => void;
  onShowWaiting: () => void;
}) {
  return (
    <>
      <Card label="Today">
        <FrontPage client={client} fresh={desk} onOpenChat={onOpenChat} onWrite={onWrite} />
      </Card>
      <Card label="Needs you">
        <h2>Needs you</h2>
        {waiting > 0 ? (
          <button type="button" className="primary" onClick={onShowWaiting}>
            {waiting === 1 ? "1 approval" : `${waiting} approvals`} in this chat
          </button>
        ) : (
          <p className="muted">Nothing. Enzo asks here before anything it can't take back.</p>
        )}
        <SessionApprovals client={client} chat={chat} version={version} />
      </Card>
      <Card label="Running now">
        <RunningNow client={client} />
      </Card>
      <Card label="Feed">
        {/* Read again when news arrives while Home is open: opening it marks it seen. */}
        <Feed
          key={unread > 0 ? "new" : "seen"}
          client={client}
          onSeen={onSeen}
          onOpen={onOpenChat}
        />
      </Card>
      <Card label="Ideas">
        <Ideas client={client} onStart={onStartIdea} onChange={onIdeasChange} />
      </Card>
      <Card label="Goals">
        <Goals client={client} />
      </Card>
      <Card label="Saved">
        <Library client={client} />
      </Card>
    </>
  );
}

/** What Projects says before the first project: what one is for, and where to start. */
function Explainer() {
  return (
    <p className="explainer">
      <span className="first">projects,</span> are a space for longer work: a trip, a move, a job
      hunt. Click + to start one.
    </p>
  );
}

/**
 * Projects: every chat but the main one, as a plain list (the main chat is Chat). `+` starts a
 * new one; "Temporary chat" sits at the bottom. The search finds chats by words and
 * meaning (EZ-10).
 */
export function ProjectsPage({
  chats,
  here,
  temporary,
  busy,
  more,
  capped,
  onMore,
  onOpen,
  onNew,
  onTemporary,
  actions,
  search,
  searchFocus,
}: {
  chats: ChatSummary[];
  here: string;
  temporary: boolean;
  busy: boolean;
  /** Older chats exist beyond those listed. */
  more: boolean;
  /** The list holds as many chats as one call gives: older ones are reached by search. */
  capped: boolean;
  onMore: () => void;
  onOpen: (id: string) => void;
  onNew: () => void;
  onTemporary: () => void;
  actions: ChatActions;
  /** Finds chats by words and meaning. */
  search: (q: string) => Promise<ChatSearch>;
  /** Counts up when the search button is pressed: the box takes the focus. */
  searchFocus: number;
}) {
  const [q, setQ] = useState("");
  const found = useChatSearch(search, q);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (searchFocus > 0) box.current?.focus();
  }, [searchFocus]);
  const projects = chats.filter((c) => !c.pinned);
  return (
    <section className="projects-page" aria-label="Projects">
      <div className="projects-head">
        <input
          ref={box}
          type="search"
          className="field"
          placeholder="Search chats"
          aria-label="Search chats"
          value={q}
          maxLength={SEARCH_MOST}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Escape" || !q) return;
            e.stopPropagation(); // Esc clears the words first
            setQ("");
          }}
        />
        <button
          type="button"
          className="round"
          aria-label="New chat"
          disabled={busy}
          onClick={onNew}
        >
          <Icon name="plus" />
        </button>
      </div>
      {q.trim() ? (
        <div className="list">
          {found && found.results.length > 0 && (
            <ul aria-label="Chats found">
              {found.results.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={c.id === here ? "room found here" : "room found"}
                    disabled={busy && c.id !== here}
                    onClick={() => {
                      setQ("");
                      onOpen(c.id);
                    }}
                  >
                    <span className="name">{c.title ?? "Untitled chat"}</span>
                    <small>{since(c.when)}</small>
                    <span className="line">{c.line}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {found?.failed && (
            <p className="muted note" role="alert">
              Search didn't work. Try again.
            </p>
          )}
          {found && !found.failed && found.results.length === 0 && (
            <p className="muted note">
              No chat matches.
              {!found.by_meaning && " Searched by words only: search by meaning is off."}
            </p>
          )}
        </div>
      ) : (
        <div className="list">
          {projects.length === 0 ? (
            !temporary && <Explainer />
          ) : (
            <ul>
              {projects.map((c) => (
                <ChatRow
                  key={c.id}
                  chat={c}
                  here={c.id === here}
                  busy={busy}
                  onOpen={onOpen}
                  actions={actions}
                />
              ))}
            </ul>
          )}
          {more && (
            <button type="button" className="ghost show-more" onClick={onMore}>
              Show more chats
            </button>
          )}
          {capped && <p className="muted note">Older chats: search finds them.</p>}
        </div>
      )}
      <ul className="group rows">
        <li>
          <button
            type="button"
            className="row"
            disabled={busy && !temporary}
            aria-current={temporary ? "page" : undefined}
            aria-label="Temporary chat"
            title="Enzo won't remember it"
            onClick={onTemporary}
          >
            <span>Temporary chat</span>
            {temporary && <small>not kept</small>}
          </button>
        </li>
      </ul>
    </section>
  );
}
