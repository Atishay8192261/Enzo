import {
  type AgentEvent,
  type Conversation,
  GatewayUnreachableError,
  type StoredMessage,
  type TurnContext,
  type WaitingMessage,
} from "@enzo/sdk";
import type { ChatAction, ChatClient, PendingApproval, WaitingItem } from "./chat.ts";
import { reasonOf } from "./present.ts";

/** A chat as it was just read, ready to show. */
export type Opened = Omit<
  Extract<ChatAction, { type: "connected" }>,
  "type" | "waiting" | "approvals"
> & {
  /** The turn that runs, how many messages were read, and how many of them started a turn. */
  turn: string | null;
  held: number;
  turns: number;
  waiting: WaitingItem[];
  approvals: PendingApproval[];
};

/** Whether a stored message started a turn: one that joined a running job did not. */
export const startsTurn = (m: StoredMessage): boolean => m.role === "user" && !m.joined;

/** The events a turn's stream may end with. */
const LAST: ReadonlySet<AgentEvent["type"]> = new Set(["done", "error", "taken_back", "answered"]);

/** What a stream came to: it ended, its connection was lost, or Enzo never took the request. */
type Heard = { how: "ended" | "lost" } | { how: "refused"; error: unknown };

/** How long after a stream that broke off, or a turn that ended just as this window went to
 * follow it, the chat is read again. */
const AGAIN_MS = 100;

/** A message Enzo does not have yet: on its way, or refused and kept here with the reason. */
interface Kept<D> {
  /** Null: the chat is being created by the message before it. */
  chat: string | null;
  item: WaitingItem;
  draft: D;
  /** Enzo could not be reached: it goes by itself once he can. */
  retry?: boolean;
}

/** A message's own id. (`crypto.randomUUID` is missing on a page served over plain http.) */
export function newId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = ((b[6] as number) & 0x0f) | 0x40;
  b[8] = ((b[8] as number) & 0x3f) | 0x80;
  const hex = [...b].map((n) => n.toString(16).padStart(2, "0")).join("");
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-");
}

export interface Outgoing<D> {
  id: string;
  text: string;
  images: string[];
  later: boolean;
  /** What the user wrote, as the surface keeps it to edit again. */
  draft: D;
}

/**
 * The chat on screen as it happens (ADR 0117): the one reply it follows, whichever window asked
 * for it, and the messages that wait. The line itself is the gateway's; this keeps the screen in
 * step with it, and holds a message until the gateway has it, so none is lost on the way.
 */
export class LiveChat<D> {
  #chat: string | null = null;
  /** How many turns the screen shows: one more in the chat is one to follow from its start. */
  #turns = 0;
  /** The turn followed, when it is known: what a Stop names, so a late one never hits the next. */
  #turn: string | null = null;
  /** The cards on screen: answered in another window, they go here too. */
  #cards = new Set<string>();
  /** Counts the streams: only the newest one is shown. */
  #stream = 0;
  #streaming = false;
  /** Something of the chat was missed: it is read whole once no reply streams. */
  #stale = false;
  /** The chat changed while a reply streamed; or, `again`, while it was being read. */
  #missed = false;
  #looking = false;
  #again = false;
  #closed = false;

  /** What the gateway holds for this chat, and what it does not have yet, of every chat. */
  #line: WaitingItem[] = [];
  #kept: Kept<D>[] = [];
  /** What the user wrote, for the messages this window sent. */
  readonly #drafts = new Map<string, Outgoing<D>>();
  /** Taken back while the gateway could not be asked: taken from it too, if it had them. */
  readonly #dropped = new Map<string, string>();
  /** Settles once the message before is the gateway's: two sent at once could change places. */
  #before: Promise<void> = Promise.resolve();
  #flushing: Promise<void> | null = null;

  constructor(
    readonly client: ChatClient,
    readonly dispatch: (action: ChatAction) => void,
    /** Reads a whole chat, ready to show. */
    readonly load: (found: Conversation) => Promise<Opened>,
    readonly context: () => TurnContext,
    /** A message this window sent is no longer only here: Enzo has it, or it was taken back. */
    readonly received: (id: string) => void = () => {},
  ) {}

  open(): void {
    this.#closed = false;
  }

  close(): void {
    this.#closed = true;
  }

  get chat(): string | null {
    return this.#chat;
  }

  get streaming(): boolean {
    return this.#streaming;
  }

  /** Nothing runs or waits here: a message sent now is answered at once. */
  get free(): boolean {
    return !this.#streaming && this.#rows().length === 0;
  }

  /** This chat is on screen now, as it was just read. A reply that runs in it is followed. */
  show(opened: Opened): void {
    this.#stream += 1; // whatever streamed before is for another screen
    this.#streaming = false;
    this.#stale = false;
    this.#missed = false;
    this.#chat = opened.conversationId;
    this.#turns = opened.turns;
    this.#turn = opened.turn;
    this.#line = opened.waiting;
    this.#cards = new Set(opened.approvals.map((a) => a.id));
    this.dispatch({ type: "connected", ...opened, waiting: this.#rows() });
    if (opened.turn && opened.conversationId) void this.#watch(opened.conversationId, opened.held);
  }

  /** Read this chat again, whole, unless a reply streams. */
  async refresh(): Promise<void> {
    if (this.#streaming) this.#missed = true;
    else if (this.#chat) this.#stale = true;
    await this.look();
  }

  /**
   * Send a message in a free chat and follow its reply. `chat` is where, made first if it has to
   * be; null when it could not be, which `chat` has said.
   */
  async send(message: Outgoing<D>, chat: () => Promise<string | null>): Promise<void> {
    const { id, text, images } = message;
    let taken = () => {};
    this.#before = new Promise((resolve) => {
      taken = resolve;
    });
    const mine = ++this.#stream;
    this.#streaming = true;
    this.#cards.clear(); // it moves on from any
    try {
      const where = await chat();
      if (where === null) {
        if (this.#stream === mine) this.#streaming = false;
        this.#hold((k) => k.chat === null, "the chat could not be made.", true);
        return;
      }
      this.#kept = this.#kept.map((k) =>
        k.chat === null ? { ...k, chat: where, item: sendable(k.item) } : k,
      );
      if (this.#stream !== mine) {
        // Another chat is on screen by now: this one gets its message all the same.
        this.#keep(where, message, undefined, true);
        return;
      }
      this.#chat = where;
      const context = { ...this.context(), id, ...(images.length ? { images } : {}) };
      const heard = await this.listen(where, (opened) =>
        this.client.send(where, text, context, undefined, () => {
          opened();
          this.received(id);
          if (this.#chat === where) {
            this.#turns += 1;
            this.#turn = id;
          }
          taken();
        }),
      );
      if (heard.how !== "refused") return;
      if (this.#chat !== where) {
        this.#keep(where, message, wordsOf(heard.error));
        return;
      }
      this.dispatch(
        heard.error instanceof GatewayUnreachableError
          ? { type: "unsent", reason: "unreachable" }
          : { type: "unsent", reason: "failed", message: reasonOf(heard.error) },
      );
    } finally {
      taken();
      void this.flush();
    }
  }

  /** This window answered a card. */
  decided(card: string): void {
    this.#cards.delete(card);
  }

  /** Follow a turn's events. What changed meanwhile is caught up with when they end. */
  async listen(
    chat: string,
    start: (opened: () => void) => AsyncIterable<AgentEvent>,
  ): Promise<Heard> {
    const mine = ++this.#stream;
    this.#streaming = true;
    const current = () => this.#stream === mine && !this.#closed;
    const heard = await this.#pump(chat, start, current);
    if (!current()) return heard;
    this.#streaming = false;
    this.#turn = null;
    if (heard.how === "lost") void this.#lookAgain(mine);
    else if (this.#stale || this.#missed || this.#line.length > 0) void this.look();
    return heard;
  }

  /** What waits or runs in this chat changed, here or in another window. */
  changed(chat: string): void {
    if (chat === this.#chat) void this.look();
  }

  /** Bring the screen in step with the gateway: what waits, and the reply that runs. */
  async look(): Promise<void> {
    this.#again = true;
    if (this.#looking) return;
    this.#looking = true;
    try {
      while (this.#again && !this.#closed) {
        this.#again = false;
        await this.#lookOnce();
      }
    } catch {
      // out of reach: the screen stays as it is, and coming back looks again
    } finally {
      this.#looking = false;
    }
  }

  async #lookOnce(): Promise<void> {
    const chat = this.#chat;
    if (!chat) return;
    const same = () => this.#chat === chat && !this.#again && !this.#closed;
    const found = await this.client.conversation(chat);
    if (!same()) return this.#retry(chat);
    this.#line = found.waiting ?? [];
    this.#redraw();
    if (this.#streaming) {
      this.#missed = true;
      if (found.turn) this.#turn = found.turn;
      return;
    }
    this.#missed = false;
    const cards = found.pending_approvals?.map((a) => a.id);
    if (cards && (cards.length !== this.#cards.size || cards.some((id) => !this.#cards.has(id))))
      this.#stale = true;
    const messages = await this.client.messages(chat);
    if (!same() || this.#streaming) return this.#retry(chat);
    const more = messages.filter(startsTurn).length - this.#turns;
    if (this.#stale || more > (found.turn ? 1 : 0)) {
      const opened = await this.load(found);
      if (!same() || this.#streaming) return this.#retry(chat);
      this.show(opened);
    } else if (found.turn) {
      this.#turn = found.turn;
      void this.#watch(chat, 0); // all but this turn is on screen
    }
  }

  /** Something changed while the chat was read: what was read may be old. */
  #retry(chat: string): void {
    if (this.#chat === chat) this.#again = true;
  }

  /** Follow the turn that runs, from what `held` messages of the chat already show. */
  async #watch(chat: string, held: number): Promise<void> {
    this.dispatch({ type: "resuming" });
    const mine = this.#stream + 1;
    const heard = await this.listen(chat, () => this.client.live(chat, held));
    if (heard.how !== "refused" || this.#stream !== mine) return;
    // It ended just now, or the gateway went away: read the chat again.
    this.dispatch({ type: "event", event: { type: "answered" }, chat });
    await this.#lookAgain(mine);
  }

  /** The stream broke off: a moment later the chat is read whole. */
  async #lookAgain(stream: number): Promise<void> {
    this.#stale = true;
    await new Promise((resolve) => setTimeout(resolve, AGAIN_MS));
    if (this.#stream === stream) await this.look();
  }

  /**
   * Feed a turn's events to the chat, while `current` says that it still follows this stream. A
   * stream that ends without its last event lost the connection: the chat stops waiting and
   * keeps what arrived.
   */
  async #pump(
    chat: string,
    start: (opened: () => void) => AsyncIterable<AgentEvent>,
    current: () => boolean,
  ): Promise<Heard> {
    let heard = false;
    let last: AgentEvent["type"] | null = null;
    try {
      for await (const event of start(() => {
        heard = true;
      })) {
        if (!current()) return { how: "ended" };
        heard = true;
        last = event.type;
        this.#hear(event);
        this.dispatch({ type: "event", event, at: Date.now(), chat });
      }
    } catch (error: unknown) {
      if (!heard) return { how: "refused", error };
      if (current() && error instanceof GatewayUnreachableError) {
        this.dispatch({ type: "gateway", online: false });
        this.dispatch({ type: "event", event: { type: "error", message: reasonOf(error) } });
        return { how: "lost" };
      }
    }
    if (!current() || (last && LAST.has(last))) return { how: "ended" };
    if (last === "joined") {
      // The message this stream was for is in another turn now: that one is followed next.
      this.dispatch({ type: "event", event: { type: "answered" }, chat });
      this.#stale = true;
      return { how: "ended" };
    }
    this.dispatch({ type: "stream_lost" });
    return { how: "lost" };
  }

  /** What an event says of the line, before the screen shows it. */
  #hear(event: AgentEvent): void {
    if (event.type === "approval_needed") this.#cards.add(event.id);
    if (event.type === "began") {
      this.#cards.clear();
      this.#turns += 1;
      this.#turn = event.turn;
      this.#line = this.#line.filter((w) => !event.messages.includes(w.id));
      for (const id of event.messages) this.#drafts.delete(id);
    } else if (event.type === "joined") {
      // Also from what is kept: it can join before this window heard that it was saved.
      this.#kept = this.#kept.filter((k) => k.item.id !== event.message);
      this.#line = this.#line.filter((w) => w.id !== event.message);
      this.#drafts.delete(event.message);
      this.#turn = event.turn;
    } else if (event.type === "answered") {
      this.#stale = true;
    }
  }

  /** Put a message in the line, behind what waits: it shows at once, and goes as soon as the
   * gateway has the one before it. */
  queue(message: Outgoing<D>): void {
    this.#keep(this.#chat, message);
  }

  #keep(
    chat: string | null,
    message: Outgoing<D>,
    refused?: { why: string; retry: boolean },
    first = false,
  ): void {
    const { id, text, images, later, draft } = message;
    const since = new Date().toISOString();
    const item: WaitingItem = { id, text, images, since, later };
    if (refused) item.unsent = refused.why;
    const kept = { chat, item, draft, retry: refused?.retry ?? false };
    this.#kept = first ? [kept, ...this.#kept] : [...this.#kept, kept];
    this.#redraw();
    void this.flush();
  }

  /** Send what is kept here, in order, one at a time. `retry`: also what could not be sent
   * while Enzo was out of reach. With its id, a message that did arrive never runs twice. */
  async flush({ retry = false } = {}): Promise<void> {
    if (retry) {
      this.#kept = this.#kept.map((k) =>
        k.retry ? { ...k, retry: false, item: sendable(k.item) } : k,
      );
      this.#redraw();
      for (const [id, chat] of [...this.#dropped]) {
        const gone = await this.client.takeBack(chat, id).then(
          () => true,
          (e: unknown) => !(e instanceof GatewayUnreachableError),
        );
        if (gone) this.#dropped.delete(id);
      }
    }
    this.#flushing ??= this.#flush().finally(() => {
      this.#flushing = null;
    });
    await this.#flushing;
  }

  async #flush(): Promise<void> {
    for (;;) {
      await this.#before;
      const next = this.#kept.find((k) => k.chat !== null && !k.item.unsent);
      if (!next?.chat) return;
      const { id, text, images, later } = next.item;
      const context = {
        ...this.context(),
        id,
        ...(later ? { later } : {}),
        ...(images.length ? { images } : {}),
      };
      try {
        await this.client.queue(next.chat, text, context);
      } catch (e: unknown) {
        const { why, retry } = wordsOf(e);
        // What waits behind it would go before it: it is held too.
        this.#hold((k) => k.item.id === id || (retry && !k.item.unsent), why, retry);
        if (retry) this.dispatch({ type: "gateway", online: false });
        continue;
      }
      this.received(id);
      if (!this.#kept.some((k) => k.item.id === id)) continue; // it joined the job meanwhile
      this.#kept = this.#kept.filter((k) => k.item.id !== id);
      this.#drafts.set(id, { id, text, images, later, draft: next.draft });
      if (next.chat !== this.#chat) continue;
      this.#line = inOrder([...this.#line.filter((w) => w.id !== id), next.item]);
      this.#redraw();
      void this.look();
    }
  }

  #hold(which: (k: Kept<D>) => boolean, why: string, retry: boolean): void {
    this.#kept = this.#kept.map((k) =>
      which(k) ? { ...k, retry, item: { ...k.item, unsent: why } } : k,
    );
    this.#redraw();
  }

  /**
   * Take a waiting message back, to edit or drop. What this window wrote comes back as it was
   * written (`draft`), another window's as the gateway holds it. Null: Enzo has it already.
   */
  async takeBack(id: string): Promise<{ draft: D } | { message: WaitingMessage } | null> {
    if (this.#kept.some((k) => k.item.id === id && !k.item.unsent)) await this.#flushing;
    const kept = this.#kept.find((k) => k.item.id === id);
    if (kept) {
      this.#kept = this.#kept.filter((k) => k !== kept);
      if (kept.retry && kept.chat) this.#dropped.set(id, kept.chat);
      this.received(id);
      this.#redraw();
      return { draft: kept.draft };
    }
    const chat = this.#chat;
    if (!chat) return null;
    const message = await this.client.takeBack(chat, id);
    void this.look();
    if (!message) return null;
    this.#line = this.#line.filter((w) => w.id !== id);
    this.#redraw();
    const mine = this.#drafts.get(id);
    this.#drafts.delete(id);
    // Changed in another window since: the words it has now are the ones to edit.
    return mine && mine.text === message.text ? { draft: mine.draft } : { message };
  }

  /** Send one that was refused again. */
  again(id: string): void {
    this.#kept = this.#kept.map((k) =>
      k.item.id === id ? { ...k, retry: false, item: sendable(k.item) } : k,
    );
    this.#redraw();
    void this.flush();
  }

  /** The waiting messages go in this order now. */
  async reorder(order: string[]): Promise<void> {
    const chat = this.#chat;
    if (!chat) return;
    this.#line = moved(this.#line, order);
    this.#redraw();
    try {
      await this.client.reorderWaiting(
        chat,
        order.filter((id) => this.#line.some((w) => w.id === id)),
      );
    } finally {
      void this.look();
    }
  }

  /** End the reply; `replyOnly`: the helpers it handed work to go on. */
  async stop(replyOnly: boolean): Promise<boolean> {
    if (!this.#chat) return false;
    const turn = this.#turn ? { turn: this.#turn } : {};
    const stopping = await this.client.stop(this.#chat, {
      ...turn,
      ...(replyOnly ? { replyOnly } : {}),
    });
    if (!stopping && this.#streaming) void this.look(); // it named a turn that is over
    return stopping;
  }

  #rows(): WaitingItem[] {
    const line = this.#line.map((w) => w.id);
    const kept = this.#kept.filter((k) => k.chat === this.#chat && !line.includes(k.item.id));
    const going = kept.filter((k) => !k.item.unsent).map((k) => k.item);
    const refused = kept.filter((k) => k.item.unsent).map((k) => k.item);
    return [...inOrder([...this.#line, ...going]), ...refused];
  }

  #redraw(): void {
    this.dispatch({ type: "waiting", chat: this.#chat, waiting: this.#rows() });
  }
}

/** The order they go in: what was added to the job that runs, then what goes later. */
const inOrder = (items: WaitingItem[]): WaitingItem[] =>
  [...items].sort((a, b) => Number(a.later) - Number(b.later));

/**
 * What waits, in the order a window asked for. One put behind a message for later goes later
 * too; one it did not name (it had not heard of it yet) still goes when it was sent to go.
 */
export function moved<T extends { id: string; later: boolean }>(line: T[], order: string[]): T[] {
  const named = line
    .filter((w) => order.includes(w.id))
    .sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  const others = line.filter((w) => !order.includes(w.id));
  const first = named.findIndex((w) => w.later);
  const joins = first < 0 ? named.length : first;
  return [
    ...named.slice(0, joins),
    ...others.filter((w) => !w.later),
    ...named.slice(joins).map((w) => ({ ...w, later: true })),
    ...others.filter((w) => w.later),
  ];
}

const sendable = ({ unsent: _, ...item }: WaitingItem): WaitingItem => item;

/** Why a message did not go, and whether it is worth sending again by itself. */
function wordsOf(e: unknown): { why: string; retry: boolean } {
  const retry = e instanceof GatewayUnreachableError;
  return { why: retry ? "Enzo can't be reached right now." : reasonOf(e), retry };
}
