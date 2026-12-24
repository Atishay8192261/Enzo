import {
  type AgentEvent,
  type Conversation,
  GatewayError,
  GatewayUnreachableError,
  type StoredMessage,
  type TurnContext,
  type Usage,
  type WaitingMessage,
} from "@enzo/sdk";
import type { ChatClient } from "./chat.ts";

/** For tests only: one chat of a gateway with its waiting line (ADR 0117), in memory. A test
 * plays Enzo: `say`, `step`, `stepDone`, `finish`. */

const USAGE: Usage = {
  input_tokens: 1,
  output_tokens: 1,
  cached_input_tokens: 0,
  calls: 1,
  cost_usd: 0,
  plan: false,
  models: [],
  model_ms: 1,
  started_at: null,
};

class Turn {
  readonly events: AgentEvent[] = [];
  /** How many messages the chat held at a save, and how many events came before it. */
  readonly saves: [number, number][] = [];
  over = false;
  #wake: (() => void)[] = [];

  constructor(readonly id: string) {}

  put(event: AgentEvent): void {
    this.events.push(event);
    this.#heard();
  }

  end(): void {
    this.over = true;
    this.#heard();
  }

  #heard(): void {
    for (const wake of this.#wake.splice(0)) wake();
  }

  async *follow(held = -1): AsyncGenerator<AgentEvent> {
    let at = this.saves.findLast(([n]) => n <= held)?.[1] ?? 0;
    for (;;) {
      while (at < this.events.length) yield this.events[at++] as AgentEvent;
      if (this.over) return;
      await new Promise<void>((wake) => this.#wake.push(wake));
    }
  }
}

export class FakeLine {
  readonly stored: StoredMessage[] = [];
  waiting: WaitingMessage[] = [];
  turn: Turn | null = null;
  /** What each turn was asked, and what joined it, in the order Enzo got it. */
  readonly got: string[] = [];
  /** Every message that arrived, with how it was sent. */
  readonly sent: { text: string; context: TurnContext }[] = [];
  readonly stops: { replyOnly?: boolean; turn?: string }[] = [];
  /** The gateway does not answer, or refuses messages with these words. */
  down = false;
  refuse: string | null = null;
  readonly #ids = new Set<string>();
  readonly #turns = new Map<string, Turn>();
  readonly #listeners = new Set<(chat: string) => void>();

  constructor(readonly chat = "c1") {}

  /** What `/events` says when something waits or runs. */
  onChange(listen: (chat: string) => void): () => void {
    this.#listeners.add(listen);
    return () => this.#listeners.delete(listen);
  }

  /** The kind of event the gateway sends every window, as `GatewayClient.events` gives it. */
  async *events(signal?: AbortSignal, opened?: () => void) {
    const heard: string[] = [];
    let wake = () => {};
    const stop = this.onChange((chat) => {
      heard.push(chat);
      wake();
    });
    signal?.addEventListener("abort", () => wake());
    opened?.();
    try {
      while (!signal?.aborted) {
        while (heard.length)
          yield { kind: "chat" as const, conversation_id: heard.shift() as string };
        await new Promise<void>((resolve) => {
          wake = resolve;
        });
      }
    } finally {
      stop();
    }
  }

  say(text: string): void {
    this.turn?.put({ type: "text", text });
  }

  step(label: string): void {
    this.turn?.put({ type: "tool_started", id: label, tool: "t", label });
  }

  /** The step ends: what waits (and was not sent for later) joins the job. */
  stepDone(label: string): void {
    const turn = this.#running();
    this.#store({
      role: "assistant",
      parts: [{ type: "tool_call", id: label, name: "t", label }],
    });
    this.#store({ role: "tool", parts: [{ type: "tool_result", call_id: label, content: "ok" }] });
    turn.put({ type: "tool_finished", id: label, tool: "t", label, status: "ok", latency_ms: 1 });
    turn.saves.push([this.stored.length, turn.events.length]);
    const joining = this.waiting.filter((w) => !w.later);
    if (!joining.length) return;
    this.waiting = this.waiting.filter((w) => w.later);
    for (const w of joining) {
      this.got.push(w.text);
      this.#store({ ...userMessage(w.text, w.images), joined: true });
      const { id: message, text, images } = w;
      const joined = { type: "joined" as const, message, turn: turn.id, text, images };
      turn.put(joined);
      this.#turns.get(message)?.put(joined);
    }
    turn.saves.push([this.stored.length, turn.events.length]);
    this.#changed();
  }

  /** The reply is written; what waits goes next. */
  finish(text: string, stop: "final_answer" | "cancelled" = "final_answer"): void {
    const turn = this.#running();
    if (stop === "final_answer")
      this.#store({ role: "assistant", parts: [{ type: "text", text }] });
    turn.put({
      type: "done",
      stop,
      text,
      steps: 0,
      cost_usd: 0,
      brain: "b",
      model: "m",
      failure: null,
      plan: false,
      usage: USAGE,
    });
    this.turn = null;
    turn.end();
    this.#changed();
    this.#next();
  }

  /** A message from another window. */
  other(id: string, text: string, { later = false } = {}): void {
    this.#add(id, text, { later });
  }

  client(): Pick<
    ChatClient,
    | "conversation"
    | "messages"
    | "send"
    | "queue"
    | "takeBack"
    | "reorderWaiting"
    | "live"
    | "stop"
    | "health"
  > {
    const line = this;
    return {
      health: async () => {
        line.#up();
        return { status: "ok", version: "1", env: "test" };
      },
      conversation: async (id: string): Promise<Conversation> => {
        line.#up();
        return {
          id,
          kind: "main",
          title: null,
          brain: null,
          running: line.turn !== null,
          turn: line.turn?.id ?? null,
          waiting: line.waiting.map((w) => ({ ...w })),
        };
      },
      messages: async () => {
        line.#up();
        return line.stored.map((m) => ({ ...m }));
      },
      send: async function* (_chat, text, context = {}, _signal, accepted) {
        await null; // a request takes a moment
        const turn = line.#add(context.id ?? crypto.randomUUID(), text, context);
        accepted?.();
        for await (const event of turn.follow()) {
          if (event.type !== "began") yield event;
          if (event.type === "joined" && event.message === turn.id) return;
        }
      },
      queue: async (_chat, text, context) => {
        await null;
        line.#add(context.id, text, context);
      },
      takeBack: async (_chat, id) => {
        line.#up();
        const taken = line.waiting.find((w) => w.id === id) ?? null;
        line.waiting = line.waiting.filter((w) => w.id !== id);
        line.#changed();
        return taken;
      },
      reorderWaiting: async (_chat, order) => {
        line.#up();
        const place = (id: string) => (order.includes(id) ? order.indexOf(id) : order.length);
        let later = false; // one put behind a message for later goes later too
        line.waiting = [...line.waiting]
          .sort((a, b) => place(a.id) - place(b.id))
          .map((w) => {
            later ||= w.later;
            return { ...w, later };
          });
        line.#changed();
      },
      live: async function* (_chat, messages) {
        line.#up();
        if (line.turn) yield* line.turn.follow(messages);
        else yield { type: "answered" };
      },
      stop: async (_chat, options = {}) => {
        line.stops.push(options);
        const stopping =
          line.turn !== null && (options.turn === undefined || options.turn === line.turn.id);
        if (stopping) line.finish("Stopped.", "cancelled");
        return stopping;
      },
    };
  }

  #running(): Turn {
    if (!this.turn) throw new Error("nothing runs in the fake chat");
    return this.turn;
  }

  #up(): void {
    if (this.down) throw new GatewayUnreachableError("http://enzo");
  }

  #add(id: string, text: string, context: TurnContext): Turn {
    this.#up();
    if (this.refuse) throw new GatewayError(`turns failed: HTTP 422: ${this.refuse}`, 422);
    this.sent.push({ text, context });
    const turn = this.#turns.get(id) ?? new Turn(id);
    if (this.#ids.has(id)) return turn; // the same message again: it never runs twice
    this.#ids.add(id);
    this.#turns.set(id, turn);
    this.waiting.push({
      id,
      text,
      images: context.images ?? [],
      since: new Date(0).toISOString(),
      later: context.later ?? false,
    });
    // What was added to the job, then what goes later: the order they go in.
    this.waiting.sort((a, b) => Number(a.later) - Number(b.later));
    this.#changed();
    this.#next();
    return turn;
  }

  #next(): void {
    const first = this.waiting[0];
    if (this.turn || !first) return;
    const rest = this.waiting.slice(1);
    const last = first.later ? 0 : rest.findIndex((w) => w.later);
    const go = [first, ...rest.slice(0, last < 0 ? undefined : last)];
    this.waiting = this.waiting.slice(go.length);
    const text = go.map((w) => w.text).join("\n\n");
    const images = go.flatMap((w) => w.images);
    const turn = this.#turns.get(first.id) ?? new Turn(first.id);
    this.turn = turn;
    this.got.push(text);
    turn.put({
      type: "began",
      turn: turn.id,
      messages: go.map((w) => w.id),
      origin: "user",
      text,
      images,
    });
    this.#store(userMessage(text, images));
    turn.saves.push([this.stored.length, turn.events.length]);
    this.#changed();
  }

  #store(message: StoredMessage): void {
    this.stored.push(message);
  }

  #changed(): void {
    for (const listen of [...this.#listeners]) listen(this.chat);
  }
}

const userMessage = (text: string, images: string[]): StoredMessage => ({
  role: "user",
  parts: [{ type: "text", text }, ...images.map((id) => ({ type: "image", id }))],
});
