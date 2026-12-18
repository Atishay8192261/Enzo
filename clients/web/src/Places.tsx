import type { ChatSearch, ChatSummary } from "@enzo/sdk";
import { useState } from "react";
import { Icon } from "./Shell.tsx";
import { type ChatActions, ChatRow, SEARCH_MOST, since, useChatSearch } from "./Workbench.tsx";

/** What Projects says before the first project: what one is for, and where to start. */
function Explainer() {
  return (
    <p className="explainer">
      <span className="first">Projects</span> are a space for longer work: a trip, a move, a job
      hunt. Press + to start one.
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
  reach = "ok",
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
  /** Whether Enzo answers yet: no list, while connecting or offline, is not "no projects". */
  reach?: "connecting" | "offline" | "ok";
}) {
  const [q, setQ] = useState("");
  const found = useChatSearch(search, q);
  const projects = chats.filter((c) => !c.pinned);
  return (
    <section className="projects-page" aria-label="Projects">
      <div className="projects-head">
        {/* Before the first project there is nothing to search: the page is the explainer and +. */}
        {(projects.length > 0 || q) && (
          <input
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
        )}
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
            reach === "connecting" ? (
              <p className="muted note" role="status">
                Loading…
              </p>
            ) : reach === "offline" ? (
              <p className="muted note" role="alert">
                Can't reach Enzo right now. It keeps trying and picks up by itself.
              </p>
            ) : (
              !temporary && <Explainer />
            )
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
