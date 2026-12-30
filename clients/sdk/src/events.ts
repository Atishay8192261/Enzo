/** Events a turn streams from the gateway. Unknown events are skipped; malformed ones throw. */

export type AgentEvent =
  | { type: "text"; text: string }
  /** `label` is the step in plain words ("Reading plan.md"); never show `tool` to people. */
  | { type: "tool_started"; id: string; tool: string; label: string }
  | {
      type: "tool_finished";
      id: string;
      tool: string;
      label: string;
      /** "ok", or why not: "declined", "not_run", "stopped", "unknown", "failed", "timeout", ... */
      status: string;
      latency_ms: number;
    }
  | {
      type: "approval_needed";
      id: string;
      tool: string;
      arguments: Record<string, unknown>;
      /** The exact action in plain words, for the approval card; null when the tool has none. */
      summary: string | null;
      /** What the action will change (e.g. the diff a merge lands); null when there is nothing. */
      detail: string | null;
      /** Private details the action includes, one plain line each (ADR 0029); often empty. */
      privacy: string[];
      /**
       * What "Approve for this session" also covers, in plain words ("pytest in ~/code/calc");
       * null when this action asks every time (ADR 0049). Absent from older gateways.
       */
      session?: string | null;
      /** When `session` is null: why it always asks, in a few words ("deletes"). */
      always_asks?: string | null;
      /** A one-time sign-in card (reference-app gap 2): the site and a username hint. */
      login?: { site: string | null; username_hint: string | null } | null;
    }
  /**
   * A step runs without a card: the user approved this kind of action for this session
   * (ADR 0049). `id` is the step's call id; `words` names the kind.
   */
  | { type: "session_approved"; id: string; tool: string; words: string }
  | {
      type: "done";
      stop: StopReason;
      text: string;
      steps: number;
      cost_usd: number | null;
      /** The brain and served model that answered (spec §1.3.6); null when none did. */
      brain: string | null;
      model: string | null;
      /** Why a brain_failure happened, e.g. "not_connected", so each client can word it. */
      failure: string | null;
      /** The user's ChatGPT plan paid for (part of) this reply, so there is no per-token cost. */
      plan: boolean;
      /** Tokens, models and time behind the reply (#49). */
      usage: Usage;
      /** Files the turn made, attached to this reply (ADR 0038); absent from older gateways. */
      files?: DeliveredFile[];
      /** Cards the turn showed (options, products, an agenda), under this reply (ADR 0042). */
      cards?: Card[];
      /** Prices the reply gave that nothing Enzo read in the chat holds (spec §14, ADR 0079). */
      unchecked?: string[];
      /** Where results Enzo never keeps came from, shown right under the reply (ADR 0080). */
      sources?: Source[];
      /** The memories and past chats this reply was written with (ADR 0084); null when none. */
      used?: Used | null;
      /** How full the chat now is (EZ-12); null when no model account is connected. */
      context?: ContextUse | null;
    }
  /**
   * Older messages were summarized before this reply, to keep the chat within the model's limits
   * (spec §5.2), or (`ok: false`) summarizing failed and the reply read the whole chat.
   * `text` says so in plain words; `turns` is how many earlier turns the summary covers.
   */
  | { type: "compacted"; text: string; turns: number; ok: boolean }
  /** A stronger model goes on: the words since the last step are not the reply (ADR 0140). */
  | { type: "unsaid" }
  /** No AI answers: Enzo keeps trying and goes on by itself (ADR 0139). Sent at each new wait. */
  | { type: "ai_away"; text: string }
  | { type: "error"; message: string }
  /** Enzo is using the browser for this chat, on `site`; null when it closed (ADR 0027). */
  | { type: "browser"; site: string | null }
  /** Enzo is using the computer for this chat, in `app`; null when it stopped (ADR 0035). */
  | { type: "computer"; app: string | null }
  /**
   * The first event of a turn another window (or Enzo itself) asked for, to a window that follows
   * it with `live` (ADR 0117): what was asked. `messages`: the ids of the messages it answers;
   * `origin`: "user", or who asked instead, as on `StoredMessage`.
   */
  | {
      type: "began";
      turn: string;
      messages: string[];
      origin: string;
      text: string;
      images: string[];
    }
  /** A message sent while Enzo worked is in the running job now (ADR 0117): `turn` answers it. */
  | { type: "joined"; message: string; turn: string; text: string; images: string[] }
  /** The message this stream was for was taken back before Enzo had it: nothing ran. */
  | { type: "taken_back" }
  /** Enzo answered this message before (it was sent twice): the chat holds the reply. */
  | { type: "answered" };

/** A file in the user's Enzo folder that a reply made or changed (ADR 0038). */
export interface DeliveredFile {
  /** Inside the Enzo folder, like `notes/plan.md`: what `GatewayClient.file` takes. */
  path: string;
  name: string;
  /** Where it is on the computer running Enzo, as typed: `~/Enzo/notes/plan.md`. */
  location: string;
  bytes: number;
  media_type: string;
}

/**
 * A source a reply must show (ADR 0080): Google Maps results carry one each, and the service
 * asks that its name ("Google Maps", never translated) and each title link back right under it.
 */
export interface Source {
  service: string;
  title: string;
  /** Always https (the gateway drops anything else). */
  url: string;
}

/**
 * What recall put in a reply's prompt (ADR 0084): a memory's words (null: forgotten since) and
 * a past chat's title (null: it has none).
 */
export interface Used {
  memories: (string | null)[];
  chats: (string | null)[];
  /** Each memory's number (`/forget 7`), beside `memories`; null for a forgotten one. Older
   * servers leave it out. */
  memory_numbers?: (number | null)[];
}

/** What a card holds (spec §10.3, ADR 0042): choices, a list, an agenda, products, an event,
 * trips or links. */
/**
 * How full a chat's prompt is before its next message, in tokens (EZ-12): what Enzo counts
 * before every call. `percent` is of `compact_at`: at 100 the next message has older messages
 * summarized first. The four parts add up to `tokens`.
 */
export interface ContextUse {
  brain: string;
  tokens: number;
  percent: number;
  compact_at: number;
  /** A prompt above this is never sent. */
  limit: number;
  /** Enzo's instructions and the tools offered. */
  instructions: number;
  /** What rode with the user's messages: memories, notes, the time they were sent. */
  recalled: number;
  /** The messages themselves. */
  chat: number;
  /** The summary of older messages, once there is one. */
  summary: number;
}

export interface Card {
  kind: "options" | "list" | "agenda" | "products" | "event" | "trips" | "links";
  title: string;
  items: CardItem[];
}

export interface CardItem {
  title: string;
  detail?: string | null;
  /** An agenda item's time, in the user's words. */
  when?: string | null;
  where?: string | null;
  /** A product's price, with its currency. */
  price?: string | null;
  /** Where it came from (http or https), and its site as people say it: `argos.co.uk/kettles`. */
  source?: string | null;
  site?: string | null;
  /** A short tag: "Best value". */
  note?: string | null;
  /** An event's day, YYYY-MM-DD, drawn as a date tile. */
  date?: string | null;
  /** A trip's leg: when it leaves and gets in ("07:27", "12:37 +1"), and from where to where. */
  depart?: string | null;
  arrive?: string | null;
  origin?: string | null;
  destination?: string | null;
  /** A trip's length ("6h 10m") and its stops ("Nonstop", "1 stop, MIA"). */
  duration?: string | null;
  stops?: string | null;
}

/** A reply a fallback brain answered (spec §1.3.4): who answered, who failed, and why. */
export interface Fallback {
  /** The model that answered. */
  answered: string;
  /** The model asked first, which was unavailable. */
  failed: string;
  /** The brain error kind: "rate_limit", "server_error", "timeout", "connection". */
  reason: string;
}

/** What brain calls used: for one reply, one turn, or a whole chat (#49). */
export interface Usage {
  input_tokens: number;
  output_tokens: number;
  /** Input read from the provider's cache (cheaper); part of `input_tokens`. */
  cached_input_tokens: number;
  calls: number;
  /** Per-token cost; null when any call has no published price (never shown as 0). */
  cost_usd: number | null;
  /** The user's ChatGPT plan paid for some of it: there is no per-token price for that. */
  plan: boolean;
  /** What the plan's calls would have cost on an API key, at published prices (#92); null or
   * absent without plan calls or a price. */
  plan_estimate_usd?: number | null;
  /** The models that answered, in order. */
  models: string[];
  /** Time spent waiting for the models (tools and approvals not included). */
  model_ms: number;
  /** When the first call started (ISO time): about when the message was sent. */
  started_at: string | null;
  /** Set when a fallback brain gave (part of) the reply; null or absent otherwise. */
  fallback?: Fallback | null;
}

export type StopReason =
  | "final_answer"
  | "approval_pending"
  | "max_steps"
  | "refusal"
  | "truncated"
  | "brain_failure"
  | "over_budget"
  | "cancelled";

type Shape = Record<
  string,
  "string" | "number" | "boolean" | "object" | "number|null" | "string|null" | "string[]"
>;

const SHAPES: Record<AgentEvent["type"], Shape> = {
  text: { text: "string" },
  tool_started: { id: "string", tool: "string", label: "string" },
  tool_finished: {
    id: "string",
    tool: "string",
    label: "string",
    status: "string",
    latency_ms: "number",
  },
  approval_needed: {
    id: "string",
    tool: "string",
    arguments: "object",
    summary: "string|null",
    detail: "string|null",
    privacy: "string[]",
  },
  done: {
    stop: "string",
    text: "string",
    steps: "number",
    cost_usd: "number|null",
    brain: "string|null",
    model: "string|null",
    failure: "string|null",
    plan: "boolean",
    usage: "object",
  },
  session_approved: { id: "string", tool: "string", words: "string" },
  compacted: { text: "string", turns: "number", ok: "boolean" },
  unsaid: {},
  ai_away: { text: "string" },
  error: { message: "string" },
  browser: { site: "string|null" },
  computer: { app: "string|null" },
  began: {
    turn: "string",
    messages: "string[]",
    origin: "string",
    text: "string",
    images: "string[]",
  },
  joined: { message: "string", turn: "string", text: "string", images: "string[]" },
  taken_back: {},
  answered: {},
};

export class MalformedEventError extends Error {
  constructor(event: string, data: string) {
    super(`malformed ${event} event: ${data.slice(0, 200)}`);
    this.name = "MalformedEventError";
  }
}

export function toAgentEvent(event: string, data: string): AgentEvent | undefined {
  if (!Object.hasOwn(SHAPES, event)) return undefined;
  const type = event as AgentEvent["type"];
  let body: unknown;
  try {
    body = JSON.parse(data);
  } catch {
    throw new MalformedEventError(event, data);
  }
  if (!matches(body, SHAPES[type])) throw new MalformedEventError(event, data);
  if (type === "done" && body.files !== undefined && !isFiles(body.files)) {
    throw new MalformedEventError(event, data);
  }
  if (type === "done" && body.cards !== undefined && !isCards(body.cards)) {
    throw new MalformedEventError(event, data);
  }
  if (
    type === "done" &&
    body.unchecked !== undefined &&
    !(Array.isArray(body.unchecked) && body.unchecked.every((p) => typeof p === "string"))
  ) {
    throw new MalformedEventError(event, data);
  }
  if (type === "done" && body.sources !== undefined && !isSources(body.sources)) {
    throw new MalformedEventError(event, data);
  }
  if (type === "done" && body.used != null && !isUsed(body.used)) {
    throw new MalformedEventError(event, data);
  }
  if (type === "done" && body.context != null && !matches(body.context, CONTEXT_SHAPE)) {
    throw new MalformedEventError(event, data);
  }
  return { type, ...body } as AgentEvent;
}

const FILE_SHAPE: Shape = {
  path: "string",
  name: "string",
  location: "string",
  bytes: "number",
  media_type: "string",
};

function isFiles(v: unknown): v is DeliveredFile[] {
  return Array.isArray(v) && v.every((f) => matches(f, FILE_SHAPE));
}

const SOURCE_SHAPE: Shape = { service: "string", title: "string", url: "string" };

/** Sources whose links are https: anything else (`javascript:`) is malformed. */
function isSources(v: unknown): v is Source[] {
  return (
    Array.isArray(v) &&
    v.every((s) => matches(s, SOURCE_SHAPE) && (s.url as string).startsWith("https://"))
  );
}

function isUsed(v: unknown): v is Used {
  const names = (l: unknown) =>
    Array.isArray(l) && l.every((s) => s === null || typeof s === "string");
  const o = v as Record<string, unknown>;
  return typeof v === "object" && v !== null && names(o.memories) && names(o.chats);
}

const CONTEXT_SHAPE: Shape = {
  brain: "string",
  tokens: "number",
  percent: "number",
  compact_at: "number",
  limit: "number",
  instructions: "number",
  recalled: "number",
  chat: "number",
  summary: "number",
};

const CARD_SHAPE: Shape = { kind: "string", title: "string" };
const ITEM_SHAPE: Shape = { title: "string" };

/** Cards and their items, every field of an item a string (or null): never markup or objects. */
function isCards(v: unknown): v is Card[] {
  return (
    Array.isArray(v) &&
    v.every(
      (c) =>
        matches(c, CARD_SHAPE) &&
        Array.isArray(c.items) &&
        c.items.every(
          (i: unknown) =>
            matches(i, ITEM_SHAPE) &&
            Object.values(i as object).every((x) => x === null || typeof x === "string"),
        ),
    )
  );
}

function matches(body: unknown, shape: Shape): body is Record<string, unknown> {
  if (typeof body !== "object" || body === null) return false;
  const o = body as Record<string, unknown>;
  return Object.entries(shape).every(([key, kind]) => {
    const v = o[key];
    if (kind === "number|null") return v === null || typeof v === "number";
    if (kind === "string|null") return v === null || typeof v === "string";
    if (kind === "object") return typeof v === "object" && v !== null && !Array.isArray(v);
    if (kind === "string[]") return Array.isArray(v) && v.every((s) => typeof s === "string");
    return typeof v === kind;
  });
}
