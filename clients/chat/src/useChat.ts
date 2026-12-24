import {
  type Brain,
  type ContextUse,
  type Conversation,
  type DeliveredFile,
  GatewayError,
  type GatewayEvent,
  GatewayUnreachableError,
  type UploadedImage,
  type Usage,
  type WaitingMessage,
} from "@enzo/sdk";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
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
import { LiveChat, newId, type Opened, startsTurn } from "./live.ts";
import { reasonOf, withAttached } from "./present.ts";
import { type FileReference, pickedPaths } from "./refs.ts";

/** Where a surface keeps the current conversation id (browser storage, a config file, ...). */
export interface ConversationMemory {
  get(): string | null;
  set(id: string): void;
}

/**
 * One connection attempt per client. React runs effects twice in development (StrictMode);
 * without this, both runs would create a conversation and race to remember theirs.
 */
const connections = new WeakMap<ChatClient, Promise<Opened>>();

/** How a surface starts: in its last chat (web), or in a fresh one (the terminal, #57). */
export type Start = "last" | "fresh";

function connect(client: ChatClient, memory: ConversationMemory, start: Start): Promise<Opened> {
  let attempt = connections.get(client);
  if (!attempt) {
    attempt = open(client, memory, start);
    connections.set(client, attempt);
    attempt.catch(() => connections.delete(client)); // allow a retry after a failure
  }
  return attempt;
}

async function open(client: ChatClient, memory: ConversationMemory, start: Start): Promise<Opened> {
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

const FRESH: Omit<Opened, "brains"> = {
  conversationId: null,
  title: null,
  brain: null,
  items: [],
  approvals: [],
  turn: null,
  held: 0,
  turns: 0,
  waiting: [],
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
): Promise<Omit<Opened, "brains">> {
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
    turn: conversation.turn ?? null,
    held: messages.length,
    turns: messages.filter(startsTurn).length,
    waiting: conversation.waiting ?? [],
    totals: usage?.total ?? NO_USAGE,
    temporary: conversation.temporary ?? false,
    pinned: conversation.pinned ?? false,
    context,
    browser: conversation.browser ?? null,
  };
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
   * Keeps what was sent until Enzo has it, for a surface that can be reloaded (the web app, case
   * A7). `keep` hears each message as it is sent; `received` that it is not only here any more.
   */
  outbox?: Outbox;
}

export interface Outbox {
  /** `text` is what goes to Enzo, `draft` what the user wrote. */
  keep: (chat: string, message: { id: string; text: string; draft: MessageDraft }) => void;
  received: (id: string) => void;
}

export const HEALTH_EVERY_MS = 3000;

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

/** Messages as they were written: a waiting one taken back to edit is written again as it was. */
export type Queued = readonly MessageDraft[];

/** A waiting message another window wrote: only its words and its images' ids are known here. */
function draftOf({ text, images }: WaitingMessage): MessageDraft {
  const image = { media_type: "image/png", width: 0, height: 0, bytes: 0, name: null };
  return {
    text,
    chosen: [],
    images: images.map((id) => ({ image: { ...image, id, stripped: [] } })),
  };
}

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
  { healthEveryMs = HEALTH_EVERY_MS, start = "last", outbox }: ChatOptions = {},
) {
  const [state, dispatch] = useReducer(reduce, initialState);
  // The first open succeeded (a fresh chat has no id yet and is still open).
  const connected = state.status !== "connecting" && state.status !== "offline";
  const latest = useRef(state);
  latest.current = state;
  const box = useRef(outbox);
  box.current = outbox;
  /** A temporary chat keeps nothing outside itself, and a new one has no id to keep it under. */
  const keepSent = useCallback((id: string, text: string, draft: MessageDraft) => {
    const { conversationId, temporary } = latest.current;
    if (conversationId && !temporary) box.current?.keep(conversationId, { id, text, draft });
  }, []);

  // The chat on screen, in step with the gateway: the reply that runs and what waits (ADR 0117).
  const live = useMemo(
    () =>
      new LiveChat<MessageDraft>(
        client,
        dispatch,
        async (found) => ({ ...(await load(client, found)), brains: latest.current.brains }),
        () => ({ timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, device }),
        (id) => box.current?.received(id),
      ),
    [client, device],
  );
  useEffect(() => {
    live.open();
    return () => live.close();
  }, [live]);

  useEffect(() => {
    let cancelled = false;
    connect(client, memory, start).then(
      (c) => {
        if (!cancelled) live.show(c);
      },
      (e: unknown) => {
        if (!cancelled) dispatch(offline(e));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [client, live, memory, start]);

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
            live.show(await connect(client, memory, start));
          },
          () => dispatch({ type: "gateway", online: false }),
        )
        .catch((e: unknown) => dispatch(offline(e)))
        .finally(() => {
          checking.current = false;
        });
    }, healthEveryMs);
    return () => clearInterval(timer);
  }, [client, live, memory, connected, healthEveryMs, start]);

  // Back again: what could not be sent goes, and the chat shows what happened meanwhile.
  const away = useRef(false);
  useEffect(() => {
    if (!connected) return;
    if (state.online && away.current) {
      void live.flush({ retry: true });
      void live.look();
    }
    away.current = !state.online;
  }, [live, connected, state.online]);

  /** Send a message now; `images`: ids of images kept with `uploadImage`, in order. */
  const send = useCallback(
    async (text: string, images: string[] = [], draft?: MessageDraft, id = newId()) => {
      if (!connected || (!text.trim() && images.length === 0)) return;
      dispatch({ type: "user_sent", text, at: Date.now(), images, id });
      const written = draft ?? { text, chosen: [], images: [] };
      keepSent(id, text, written);
      await live.send({ id, text, images, later: false, draft: written }, async () => {
        if (state.conversationId) return state.conversationId;
        // A fresh chat becomes real with its first message, with any model chosen before it.
        try {
          const made = client.createConversation("main", undefined, state.brain, state.temporary);
          const chat = (await made).id;
          if (!state.temporary) memory.set(chat); // a temporary chat is not reopened next time
          dispatch({ type: "created", conversationId: chat });
          return chat;
        } catch (e: unknown) {
          dispatch(
            e instanceof GatewayUnreachableError
              ? { type: "unsent", reason: "unreachable" }
              : { type: "unsent", reason: "failed", message: reasonOf(e) },
          );
          return null;
        }
      });
    },
    [client, live, memory, connected, state.conversationId, state.brain, state.temporary, keepSent],
  );

  /**
   * Send now, or, while Enzo works in this chat, into its line (ADR 0117): the message joins the
   * job after its current step, or with `later` goes when Enzo is done.
   */
  const sendOrQueue = useCallback(
    (draft: MessageDraft, { later = false }: { later?: boolean } = {}) => {
      const text = queuedText([draft]);
      const images = draft.images.map(({ image }) => image.id);
      if (live.free) return void send(text, images, draft);
      if (!text.trim() && images.length === 0) return;
      const id = newId();
      keepSent(id, text, draft);
      live.queue({ id, text, images, later, draft });
    },
    [live, send, keepSent],
  );

  /** What went wrong with something the user pressed, said in the chat. */
  const failed = useCallback((e: unknown) => {
    dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
  }, []);

  /** Take a waiting message out of the line, to edit it; null when Enzo has it already. */
  const takeBack = useCallback(
    async (id: string): Promise<MessageDraft | null> => {
      try {
        const back = await live.takeBack(id);
        if (!back) return null;
        return "draft" in back ? back.draft : draftOf(back.message);
      } catch (e: unknown) {
        failed(e);
        return null;
      }
    },
    [live, failed],
  );

  /** Put the waiting messages in this order. */
  const reorder = useCallback(
    (order: string[]) => live.reorder(order).catch(failed),
    [live, failed],
  );

  /** Send a waiting message that was refused again. */
  const sendAgain = useCallback((id: string) => live.again(id), [live]);

  /** Send the last message that did not go through again (/retry, #44). False: there is none. */
  const resend = useCallback(async (): Promise<boolean> => {
    const last = state.items.findLast((i) => i.role === "user");
    if (!last?.unsent) return false;
    // With the id it had: if Enzo did get it, it does not run twice.
    await send(last.text, last.images ?? [], undefined, last.id);
    return true;
  }, [state.items, send]);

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
        live.decided(approvalId);
        dispatch({ type: "approval_decided", id: approvalId, approved, session });
        dispatch({ type: "resuming", at: Date.now() });
        const heard = await live.listen(id, () => client.resume(id));
        if (heard.how === "refused") {
          if (heard.error instanceof GatewayUnreachableError)
            dispatch({ type: "gateway", online: false });
          failed(heard.error);
        }
      } catch (e: unknown) {
        // Answered already (another window, or before a restart): show the chat as the gateway
        // has it. The window that answered runs the step, and this one follows it (#139).
        const opened =
          e instanceof GatewayError && e.status === 409
            ? await load(client, await client.conversation(id)).catch(() => null)
            : null;
        if (opened && !opened.approvals.some((a) => a.id === approvalId)) {
          live.show({ ...opened, brains: latest.current.brains });
        } else {
          failed(e);
        }
      } finally {
        sending.current.delete(approvalId);
        setDeciding([...sending.current]);
      }
    },
    [client, live, state.conversationId, failed],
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

  /** Stop the reply being written (Esc in the terminal, Stop on the web), and the helpers it
   * handed work to; `replyOnly`: they go on ("Send now"). What arrived stays, and what waits
   * goes next. */
  const stop = useCallback(
    async ({ replyOnly = false }: { replyOnly?: boolean } = {}): Promise<boolean> => {
      try {
        const stopping = await live.stop(replyOnly);
        // The browser closes at once on Stop, also while a step waits for an answer and no
        // reply is streaming to say so (ADR 0027).
        if (stopping) {
          dispatch({ type: "event", event: { type: "browser", site: null } });
          // So does a computer task (ADR 0035).
          dispatch({ type: "event", event: { type: "computer", app: null } });
        }
        return stopping;
      } catch (e: unknown) {
        failed(e);
        return false;
      }
    },
    [live, failed],
  );

  /** Start a new conversation; the old one stays saved on the gateway. Resolves to the new
   * chat's id, "" for a fresh chat (it gets an id with its first message), or null when it could
   * not be made (the error is shown in the chat, which stays as it was). A `temporary` chat is
   * not remembered (ADR 0065). */
  const newChat = useCallback(
    async ({ temporary = false }: { temporary?: boolean } = {}): Promise<string | null> => {
      if (start === "fresh") {
        live.show({ ...FRESH, brains: state.brains, temporary });
        return "";
      }
      try {
        const conversation = await client.createConversation("main", undefined, null, temporary);
        // A temporary chat is not the one the app reopens next time.
        if (!temporary) memory.set(conversation.id);
        live.show({
          ...FRESH,
          conversationId: conversation.id,
          brains: state.brains,
          brain: conversation.brain,
          temporary,
        });
        return conversation.id;
      } catch (e: unknown) {
        dispatch({ type: "event", event: { type: "error", message: reasonOf(e) } });
        return null;
      }
    },
    [client, live, memory, state.brains, start],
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
        live.show({ ...opened, brains: state.brains });
      } catch (e: unknown) {
        // Not a chat (a typed id) or one that is gone: say so, not the gateway's raw 404 or 422.
        const gone = e instanceof GatewayError && (e.status === 404 || e.status === 422);
        const said = gone ? "That chat isn't there: it may have been deleted." : reasonOf(e);
        dispatch({ type: "event", event: { type: "error", message: said } });
      }
    },
    [client, live, memory, state.brains],
  );

  /** The chat's new name, after the gateway took it (/rename). */
  const renamed = useCallback((title: string) => dispatch({ type: "renamed", title }), []);
  const pinned = useCallback((on: boolean) => dispatch({ type: "pinned", pinned: on }), []);
  /** See what waits, runs or ran in this chat while nothing told this window. */
  const catchUp = useCallback(() => live.look(), [live]);
  /** Read the chat on screen again: a helper changed it in the background. */
  const refresh = useCallback(() => live.refresh(), [live]);

  /** A reminder, task report or helper's news arrived while the app is open (spec §9.3,
   * §9.5): shown in the chat on screen. A helper's own chat, or the chat its lines belong to,
   * is reopened instead, so its steps and Enzo's review of its report appear in place. */
  const reminded = useCallback(
    (event: GatewayEvent) => {
      const here = latest.current.conversationId;
      if (event.kind === "chat") return live.changed(event.conversation_id);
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
    [live, refresh],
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
    catchUp,
    stop,
    sendOrQueue,
    takeBack,
    reorder,
    sendAgain,
  } satisfies {
    sendOrQueue: (draft: MessageDraft, options?: { later?: boolean }) => void;
    takeBack: (id: string) => Promise<MessageDraft | null>;
    reorder: (order: string[]) => Promise<void>;
    sendAgain: (id: string) => void;
    refresh: () => Promise<void>;
    catchUp: () => Promise<void>;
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
    stop: (options?: { replyOnly?: boolean }) => Promise<boolean>;
  };
}
