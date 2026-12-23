import {
  type AgentEvent,
  type Brain,
  type ContextUse,
  type Conversation,
  type DeliveredFile,
  GatewayError,
  type GatewayEvent,
  GatewayUnreachableError,
  type UploadedImage,
  type Usage,
} from "@enzo/sdk";
import { type Dispatch, useCallback, useEffect, useReducer, useRef, useState } from "react";
import {
  type ChatAction,
  type ChatClient,
  type ChatItem,
  type ChatState,
  type ContextClient,
  eventText,
  type HelpersClient,
  initialState,
  loginOf,
  NO_USAGE,
  type PendingApproval,
  reduce,
  type TypedSignIn,
  toItems,
  type WorkflowsClient,
} from "./chat.ts";
import { reasonOf, withAttached } from "./present.ts";
import { type FileReference, pickedPaths } from "./refs.ts";

/** Where a surface keeps the current conversation id (browser storage, a config file, ...). */
export interface ConversationMemory {
  get(): string | null;
  set(id: string): void;
}

interface Connection {
  /** Null: a fresh chat, created when its first message is sent. */
  conversationId: string | null;
  title: string | null;
  brains: Brain[];
  brain: string | null;
  items: ChatItem[];
  approvals: PendingApproval[];
  running: boolean;
  totals: Usage;
  temporary: boolean;
  pinned: boolean;
  context: ContextUse | null;
  browser: string | null;
}

/**
 * One connection attempt per client. React runs effects twice in development (StrictMode);
 * without this, both runs would create a conversation and race to remember theirs.
 */
const connections = new WeakMap<ChatClient, Promise<Connection>>();

/** How a surface starts: in its last chat (web), or in a fresh one (the terminal, #57). */
export type Start = "last" | "fresh";

function connect(
  client: ChatClient,
  memory: ConversationMemory,
  start: Start,
): Promise<Connection> {
  let attempt = connections.get(client);
  if (!attempt) {
    attempt = open(client, memory, start);
    connections.set(client, attempt);
    attempt.catch(() => connections.delete(client)); // allow a retry after a failure
  }
  return attempt;
}

async function open(
  client: ChatClient,
  memory: ConversationMemory,
  start: Start,
): Promise<Connection> {
  await client.health();
  const brains = await client.brains();
  if (start === "fresh") return { ...FRESH, brains };
  const saved = memory.get();
  let conversation = saved ? await client.conversation(saved).catch(() => null) : null;
  if (!conversation) {
    conversation = await client.createConversation("main");
    memory.set(conversation.id);
  }
  return { ...(await load(client, conversation)), brains };
}

const FRESH: Omit<Connection, "brains"> = {
  conversationId: null,
  title: null,
  brain: null,
  items: [],
  approvals: [],
  running: false,
  totals: NO_USAGE,
  temporary: false,
  pinned: false,
  context: null,
  browser: null,
};

/** Everything a chat shows when it opens: its words, steps, open cards and what it used. */
async function load(
  client: ChatClient,
  conversation: Conversation,
): Promise<Omit<Connection, "brains">> {
  const helping = (client as Partial<HelpersClient>).conversationHelpers;
  const running = (client as Partial<WorkflowsClient>).conversationWorkflows;
  const measure = (client as Partial<ContextClient>).context;
  const [messages, usage, notices, helpers, workflows, context] = await Promise.all([
    client.messages(conversation.id),
    // Without these the chat still opens; it just shows no totals or past reminders yet.
    client.usage(conversation.id).catch(() => null),
    client.conversationScheduled(conversation.id).catch(() => []),
    helping ? helping.call(client, conversation.id).catch(() => []) : [],
    running ? running.call(client, conversation.id).catch(() => []) : [],
    measure ? measure.call(client, conversation.id).catch(() => null) : null,
  ]);
  const items = toItems(messages, usage, notices, helpers, workflows);
  return {
    conversationId: conversation.id,
    title: conversation.title,
    brain: conversation.brain,
    items,
    // An approval left open when the app closed is shown again, so it can be answered (#39).
    approvals: (conversation.pending_approvals ?? []).map(
      ({ id, tool, summary, detail, privacy, session, always_asks, login, ...rest }) => ({
        id,
        tool,
        arguments: rest.arguments,
        summary,
        detail,
        privacy: privacy ?? [],
        session: session ?? null,
        alwaysAsks: always_asks ?? null,
        login: loginOf(login),
      }),
    ),
    running: conversation.running ?? false,
    totals: usage?.total ?? NO_USAGE,
    temporary: conversation.temporary ?? false,
    pinned: conversation.pinned ?? false,
    context,
    browser: conversation.browser ?? null,
  };
}

/**
 * Feed a turn's events to the chat. A message the gateway refused never reached Enzo: it is
 * marked "not sent" (#46). A stream that ends without its last event lost the connection: the
 * chat stops waiting and keeps what arrived.
 */
async function pump(
  start: () => AsyncIterable<AgentEvent>,
  dispatch: Dispatch<ChatAction>,
  {
    sending,
    chat = null,
    onHeard,
  }: { sending: boolean; chat?: string | null; onHeard?: () => void },
): Promise<void> {
  let heard = false;
  let finished = false;
  try {
    for await (const event of start()) {
      if (!heard) onHeard?.();
      heard = true;
      if (event.type === "done" || event.type === "error") finished = true;
      dispatch({ type: "event", event, at: Date.now(), chat });
    }
  } catch (e: unknown) {
    if (sending && !heard) {
      const busy = e instanceof GatewayError && e.status === 409;
      dispatch(
        busy
          ? { type: "unsent", reason: "busy" }
          : e instanceof GatewayUnreachableError
            ? { type: "unsent", reason: "unreachable" }
            : { type: "unsent", reason: "failed", message: reasonOf(e) },
      );
      return;
    }
    if (e instanceof GatewayUnreachableError) {
      dispatch({ type: "gateway", online: false });
      dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
      return;
    }
    if (!heard) {
      dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
      return;
    }
  }
  if (!finished) dispatch({ type: "stream_lost" });
}

/** With the HTTP code: an app reads it to tell signed out from out of reach. */
const rawMessage = (e: unknown) => (e instanceof Error ? e.message : String(e));

export interface ChatOptions {
  /** How often to check that the gateway still answers (#44). Tests make it short. */
  healthEveryMs?: number;
  /**
   * "last" reopens the chat this surface used last (the default). "fresh" starts a new chat that
   * is only created when its first message is sent, so nothing is drawn twice and no empty chats
   * pile up (#57). New chats started later are made the same way.
   */
  start?: Start;
  /**
   * Called when Enzo has messages a send handed on: its reply to them started. `texts` are the
   * messages as the app passed them (one per waiting draft). An app that keeps sent words until
   * Enzo has them (the web app's drafts, case A7) forgets them here.
   */
  received?: (chat: string, texts: readonly string[]) => void;
}

export const HEALTH_EVERY_MS = 3000;

/** Following a turn another window runs (#139): a read a second, for up to ten minutes, until
 * two reads in a row find it ended. */
const FOLLOW_EVERY_MS = 1000;
const FOLLOW_READS = 600;
const FOLLOW_QUIET = 2;

export interface Placeholder {
  at: number;
  tag: string;
}

export interface MessageDraft {
  text: string;
  chosen: readonly FileReference[];
  documents?: readonly DeliveredFile[];
  pastes?: readonly (Placeholder & { text: string })[];
  images: readonly { image: UploadedImage; placeholder?: Placeholder }[];
}

/** A message typed while Enzo replies (ADR 0060): each submitted draft stays editable. */
export type Queued = readonly MessageDraft[];

export function draftText({ text, pastes = [] }: MessageDraft): string {
  let end = 0;
  let value = "";
  for (const paste of pastes) {
    value += text.slice(end, paste.at) + paste.text;
    end = paste.at + paste.tag.length;
  }
  return value + text.slice(end);
}

export function queuedText(queued: Queued): string {
  return queued
    .map((draft) => {
      const text = draftText(draft);
      const chosen = draft.chosen.map(({ at, path }) => ({
        at:
          at +
          (draft.pastes ?? []).reduce(
            (delta, paste) => delta + (paste.at < at ? paste.text.length - paste.tag.length : 0),
            0,
          ),
        path,
      }));
      return withAttached(text.trim(), [
        ...(draft.documents ?? []),
        ...pickedPaths(text, chosen).map((path) => ({ path })),
      ]);
    })
    .filter(Boolean)
    .join("\n\n");
}

/** The gateway could not be used: unreachable, or it refused this app's token (401). */
function offline(e: unknown): ChatAction {
  return {
    type: "offline",
    error: rawMessage(e),
    refused: e instanceof GatewayError && e.status === 401,
  };
}

export function useChat(
  client: ChatClient,
  memory: ConversationMemory,
  device: string,
  { healthEveryMs = HEALTH_EVERY_MS, start = "last", received }: ChatOptions = {},
) {
  const [state, dispatch] = useReducer(reduce, initialState);
  const heard = useRef(received);
  heard.current = received;
  // The first open succeeded (a fresh chat has no id yet and is still open).
  const connected = state.status !== "connecting" && state.status !== "offline";

  useEffect(() => {
    let cancelled = false;
    connect(client, memory, start).then(
      (c) => {
        if (!cancelled) dispatch({ type: "connected", ...c });
      },
      (e: unknown) => {
        if (!cancelled) dispatch(offline(e));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [client, memory, start]);

  // Keep checking the gateway: say when it stops answering, and pick up again when it is
  // back, without the user doing anything (#44). Before the first connection succeeded, a
  // successful check connects.
  const checking = useRef(false);
  useEffect(() => {
    const timer = setInterval(() => {
      if (checking.current) return;
      checking.current = true;
      client
        .health()
        .then(
          async () => {
            if (connected) return dispatch({ type: "gateway", online: true });
            dispatch({ type: "connected", ...(await connect(client, memory, start)) });
          },
          () => dispatch({ type: "gateway", online: false }),
        )
        .catch((e: unknown) => dispatch(offline(e)))
        .finally(() => {
          checking.current = false;
        });
    }, healthEveryMs);
    return () => clearInterval(timer);
  }, [client, memory, connected, healthEveryMs, start]);

  /** Send a message; `images`: ids of images kept with `uploadImage`, in order. */
  const send = useCallback(
    async (text: string, images: string[] = [], texts: readonly string[] = [text]) => {
      if (!connected || (!text.trim() && images.length === 0)) return;
      dispatch({ type: "user_sent", text, at: Date.now(), images });
      let id = state.conversationId;
      if (!id) {
        // A fresh chat becomes real with its first message, with any model chosen before it.
        try {
          const made = client.createConversation("main", undefined, state.brain, state.temporary);
          id = (await made).id;
        } catch (e: unknown) {
          dispatch(
            e instanceof GatewayUnreachableError
              ? { type: "unsent", reason: "unreachable" }
              : { type: "unsent", reason: "failed", message: reasonOf(e) },
          );
          return;
        }
        if (!state.temporary) memory.set(id); // a temporary chat is not reopened next time
        dispatch({ type: "created", conversationId: id });
      }
      const chat = id;
      const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const context = { timezone, device, ...(images.length ? { images } : {}) };
      const onHeard = () => heard.current?.(chat, texts);
      await pump(() => client.send(chat, text, context), dispatch, {
        sending: true,
        chat,
        onHeard,
      });
    },
    [client, memory, connected, state.conversationId, state.brain, state.temporary, device],
  );

  // Messages typed while a reply runs wait here, one per chat, and go as one message when the
  // reply ends and no card waits for an answer (ADR 0060). Stop ends the reply, so they go then.
  const [queue, setQueue] = useState<Record<string, Queued>>({});
  const here = state.conversationId;
  const queued = here ? (queue[here] ?? null) : null;

  const sendDrafts = useCallback(
    (drafts: Queued) =>
      send(
        queuedText(drafts),
        drafts.flatMap(({ images }) => images.map(({ image }) => image.id)),
        drafts.map((d) => d.text),
      ),
    [send],
  );

  /** Send now, or, while Enzo replies in this chat, after the reply (added to what waits). */
  const sendOrQueue = useCallback(
    (draft: MessageDraft) => {
      const id = state.conversationId;
      if (!id || state.status !== "streaming") return void sendDrafts([draft]);
      setQueue((all) => ({ ...all, [id]: [...(all[id] ?? []), draft] }));
    },
    [sendDrafts, state.conversationId, state.status],
  );

  /** Take back what waits in this chat (to edit it); null when nothing does. */
  const unqueue = useCallback((): Queued | null => {
    if (!here || !queue[here]) return null;
    const taken = queue[here];
    setQueue(({ [here]: _, ...rest }) => rest);
    return taken;
  }, [here, queue]);

  useEffect(() => {
    if (!here || !queued || state.status !== "ready" || !state.online) return;
    if (state.approvals.length > 0) return; // the card first: the answer may change things
    setQueue(({ [here]: _, ...rest }) => rest);
    void sendDrafts(queued);
  }, [here, queued, state.status, state.online, state.approvals.length, sendDrafts]);

  /** Send the last message that did not go through again (/retry, #44). False: there is none. */
  const resend = useCallback(async (): Promise<boolean> => {
    const last = state.items.findLast((i) => i.role === "user");
    if (!last?.unsent) return false;
    await send(last.text, last.images ?? []);
    return true;
  }, [state.items, send]);

  // The window that answered a card runs its step; another window reads the chat until that
  // turn has ended (and shows its reply or next card), never resuming it itself (#139). The
  // gateway may not have started the step yet: the turn counts as ended after quiet reads.
  const follow = useCallback(
    async (id: string) => {
      let quiet = 0;
      for (let read = 0; read < FOLLOW_READS && quiet < FOLLOW_QUIET; read++) {
        await new Promise((r) => setTimeout(r, FOLLOW_EVERY_MS));
        const now = latest.current;
        if (!mounted.current || now.conversationId !== id || now.status === "streaming") return;
        const opened = await client
          .conversation(id)
          .then((c) => load(client, c))
          .catch(() => null);
        const after = latest.current;
        if (!opened || after.conversationId !== id || after.status === "streaming") return;
        quiet = opened.running ? 0 : quiet + 1;
        dispatch({ type: "connected", ...opened, brains: after.brains });
      }
    },
    [client],
  );
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // Cards whose answer is on its way: answered once, however often a button is pressed (#139).
  const [deciding, setDeciding] = useState<readonly string[]>([]);
  const sending = useRef(new Set<string>());
  const decide = useCallback(
    async (approvalId: string, approved: boolean, session = false, typed?: TypedSignIn) => {
      const id = state.conversationId;
      if (!id || sending.current.has(approvalId)) return;
      sending.current.add(approvalId);
      setDeciding([...sending.current]);
      try {
        // A one-time sign-in card is answered with what the user typed, never with a bare yes.
        if (approved && typed && client.signInOnce)
          await client.signInOnce(id, approvalId, typed.username, typed.password);
        else await client.decide(id, approvalId, approved, session);
        dispatch({ type: "approval_decided", id: approvalId, approved, session });
        dispatch({ type: "resuming", at: Date.now() });
        await pump(() => client.resume(id), dispatch, { sending: false, chat: id });
      } catch (e: unknown) {
        // Answered already (another window, or before a restart): show the chat as the gateway
        // has it. The window that answered runs the step; this one never resumes it again.
        const opened =
          e instanceof GatewayError && e.status === 409
            ? await load(client, await client.conversation(id)).catch(() => null)
            : null;
        if (opened && !opened.approvals.some((a) => a.id === approvalId)) {
          dispatch({ type: "connected", ...opened, brains: latest.current.brains });
          void follow(id);
        } else {
          dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
        }
      } finally {
        sending.current.delete(approvalId);
        setDeciding([...sending.current]);
      }
    },
    [client, state.conversationId, follow],
  );

  const chooseBrain = useCallback(
    async (brain: string | null) => {
      const id = state.conversationId;
      // A fresh chat keeps the choice until it is created with it.
      if (id) await client.chooseBrain(id, brain);
      dispatch({ type: "brain_chosen", brain });
    },
    [client, state.conversationId],
  );

  /** Stop the reply being written (Esc in the terminal, Stop on the web). What arrived stays. */
  const stop = useCallback(async (): Promise<boolean> => {
    const id = state.conversationId;
    if (!id) return false;
    try {
      const stopping = await client.stop(id);
      // The browser closes at once on Stop, also while a step waits for an answer and no
      // reply is streaming to say so (ADR 0027).
      if (stopping) {
        dispatch({ type: "event", event: { type: "browser", site: null } });
        // So does a computer task (ADR 0035).
        dispatch({ type: "event", event: { type: "computer", app: null } });
      }
      return stopping;
    } catch (e: unknown) {
      dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
      return false;
    }
  }, [client, state.conversationId]);

  /** Start a new conversation; the old one stays saved on the gateway. Resolves to the new
   * chat's id, "" for a fresh chat (it gets an id with its first message), or null when it could
   * not be made (the error is shown in the chat, which stays as it was). A `temporary` chat is
   * not remembered (ADR 0065). */
  const newChat = useCallback(
    async ({ temporary = false }: { temporary?: boolean } = {}): Promise<string | null> => {
      if (start === "fresh") {
        dispatch({ type: "connected", ...FRESH, brains: state.brains, temporary });
        return "";
      }
      try {
        const conversation = await client.createConversation("main", undefined, null, temporary);
        // A temporary chat is not the one the app reopens next time.
        if (!temporary) memory.set(conversation.id);
        dispatch({
          type: "connected",
          conversationId: conversation.id,
          brains: state.brains,
          brain: conversation.brain,
          items: [],
          temporary,
        });
        return conversation.id;
      } catch (e: unknown) {
        dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
        return null;
      }
    },
    [client, memory, state.brains, start],
  );

  /** Make this temporary chat an ordinary one (/keep, "Keep this chat"). False when it failed
   * (the error is shown in the chat). */
  const keep = useCallback(async (): Promise<boolean> => {
    const id = state.conversationId;
    try {
      if (id) await client.keepConversation(id); // a fresh chat is simply made ordinary
      if (id) memory.set(id);
      dispatch({ type: "kept" });
      return true;
    } catch (e: unknown) {
      dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
      return false;
    }
  }, [client, memory, state.conversationId]);

  /** Open a past chat (#38): its words, steps, open cards and what it used, as it was left. */
  const openChat = useCallback(
    async (conversationId: string) => {
      try {
        const opened = await load(client, await client.conversation(conversationId));
        memory.set(conversationId);
        dispatch({ type: "connected", ...opened, brains: state.brains });
      } catch (e: unknown) {
        // Not a chat (a typed id) or one that is gone: say so, not the gateway's raw 404 or 422.
        const gone = e instanceof GatewayError && (e.status === 404 || e.status === 422);
        const said = gone ? "That chat isn't there: it may have been deleted." : reasonOf(e);
        dispatch({ type: "event", event: { type: "error", message: said } });
      }
    },
    [client, memory, state.brains],
  );

  /** The chat's new name, after the gateway took it (/rename). */
  const renamed = useCallback((title: string) => dispatch({ type: "renamed", title }), []);
  const pinned = useCallback((on: boolean) => dispatch({ type: "pinned", pinned: on }), []);
  /** Reopen the chat on screen from the gateway: a helper changed it in the background. */
  const latest = useRef(state);
  latest.current = state;
  const refresh = useCallback(async () => {
    // Read the state when it is needed: it may change while the chat loads.
    const now = (): ChatState => latest.current;
    const id = now().conversationId;
    if (!id || now().status === "streaming") return;
    try {
      const opened = await load(client, await client.conversation(id));
      if (now().conversationId !== id || now().status === "streaming") return;
      dispatch({ type: "connected", ...opened, brains: now().brains });
    } catch {
      // the chat on screen stays as it is; the next event tries again
    }
  }, [client]);

  /** A reminder, task report or helper's news arrived while the app is open (spec §9.3,
   * §9.5): shown in the chat on screen. A helper's own chat, or the chat its lines belong to,
   * is reopened instead, so its steps and Enzo's review of its report appear in place. */
  const reminded = useCallback(
    (event: GatewayEvent) => {
      const here = latest.current.conversationId;
      if (event.kind === "workflow") {
        if (!here || event.conversation_id !== here) {
          // A run that reports to another chat: its line shows here, its result there.
          dispatch({ type: "notice", text: event.words });
        } else if (latest.current.status === "streaming") {
          // A reply streams: shown now, in place once the chat is read again.
          dispatch({ type: "workflow", text: event.words, run: event.run, result: event.result });
        } else {
          void refresh();
        }
        return;
      }
      if (event.kind === "brief") {
        // The whole brief shows where the user is; in its own chat, in place once read again.
        if (here && event.conversation_id === here && latest.current.status !== "streaming") {
          void refresh();
        } else {
          dispatch({ type: "brief", text: event.text, late: event.late, due: event.due });
        }
        return;
      }
      if (
        event.kind === "helper" &&
        here &&
        (event.chat_id === here || event.conversation_id === here)
      ) {
        void refresh();
        return;
      }
      const text = eventText(event);
      if (!text) return;
      dispatch(event.kind === "helper" ? { type: "notice", text } : { type: "scheduled", text });
    },
    [refresh],
  );

  /** Reload the catalog, e.g. after an account was connected and more models became available. */
  const refreshBrains = useCallback(async () => {
    dispatch({ type: "brains_loaded", brains: await client.brains() });
  }, [client]);

  return {
    state,
    send,
    resend,
    decide,
    deciding,
    chooseBrain,
    refreshBrains,
    newChat,
    keep,
    openChat,
    renamed,
    pinned,
    reminded,
    refresh,
    stop,
    queued,
    sendOrQueue,
    unqueue,
  } satisfies {
    queued: Queued | null;
    sendOrQueue: (draft: MessageDraft) => void;
    unqueue: () => Queued | null;
    refresh: () => Promise<void>;
    renamed: (title: string) => void;
    /** The open chat became the main one, or stopped being it. */
    pinned: (pinned: boolean) => void;
    reminded: (event: GatewayEvent) => void;
    state: ChatState;
    openChat: (conversationId: string) => Promise<void>;
    send: (text: string, images?: string[]) => Promise<void>;
    resend: () => Promise<boolean>;
    decide: (
      id: string,
      approved: boolean,
      session?: boolean,
      typed?: TypedSignIn,
    ) => Promise<void>;
    /** Cards whose answer is on its way. */
    deciding: readonly string[];
    chooseBrain: (brain: string | null) => Promise<void>;
    refreshBrains: () => Promise<void>;
    newChat: (options?: { temporary?: boolean }) => Promise<string | null>;
    keep: () => Promise<boolean>;
    stop: () => Promise<boolean>;
  };
}
