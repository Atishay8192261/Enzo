import type {
  AgentEvent,
  Brain,
  Card,
  ConnectorPreview,
  ConnectorSignInStart,
  ContextUse,
  ConversationUsage,
  DeliveredFile,
  GatewayClient,
  GatewayEvent,
  HelperNotice,
  ScheduledNotice,
  Source,
  StoredMessage,
  StoredPart,
  Usage,
  Used,
  WaitingMessage,
  WorkflowNotice,
} from "@enzo/sdk";
import { reasonOf } from "./present.ts";
import { type WaitOptions, waitForSignIn } from "./signIn.ts";
import { usedWords } from "./used.ts";

/** What the chat UI needs from the gateway. A narrow interface keeps the UI testable. */
export type ChatClient = Pick<
  GatewayClient,
  | "health"
  | "brains"
  | "createConversation"
  | "keepConversation"
  | "conversation"
  | "messages"
  | "chooseBrain"
  | "send"
  | "resume"
  | "decide"
  | "stop"
  | "usage"
  | "conversationScheduled"
  | "live"
  | "queue"
  | "takeBack"
  | "reorderWaiting"
> &
  /** Answering a one-time sign-in card (reference-app gap 2); older surfaces leave it out. */
  Partial<Pick<GatewayClient, "signInOnce">>;

/** The user's playbooks: list, show, edit (in the app or an editor), delete (ADR 0050). */
export type PlaybooksClient = Pick<
  GatewayClient,
  "playbooks" | "playbook" | "savePlaybook" | "openPlaybook" | "deletePlaybook"
>;

/** Memories brought over from another assistant (ADR 0064), and the switch that keeps sensitive
 * topics out of memory (ADR 0089), both in the Memories settings. */
export type ImportClient = Pick<
  GatewayClient,
  "importPrompt" | "readImport" | "saveImport" | "sensitiveTopics" | "setSensitiveTopics"
>;

/** What an import did, in one sentence: "Saved 7 memories and 1 fact about people." */
export function importedWords({ memories, people }: { memories: number; people: number }): string {
  const parts = [
    memories ? `${memories} ${memories === 1 ? "memory" : "memories"}` : "",
    people ? `${people} ${people === 1 ? "fact" : "facts"} about people` : "",
  ].filter(Boolean);
  return parts.length ? `Saved ${parts.join(" and ")}.` : "Nothing new to save.";
}

/** About you: the user's standing instructions (ADR 0061). */
export type AboutClient = Pick<GatewayClient, "about" | "saveAbout" | "openAbout">;
/** The tools a connector preview showed as only reading (ADR 0062): sent with the yes, so a
 * server cannot later relabel a write as a read and skip the approval card. */
export function readsOf(preview: { tools: { name: string; changes: boolean }[] }): string[] {
  return preview.tools.filter((t) => !t.changes).map((t) => t.name);
}

/**
 * A typed command line split into words as a shell would for the simple cases: spaces separate,
 * '…' keeps everything inside, "…" keeps everything but \" and \\. A backslash elsewhere is
 * kept as it is (a Windows path). The word at `addressAt` (where the server's address goes) is
 * taken whole when it starts http:// or https://, as an apostrophe is part of an address; in a
 * local command's arguments quotes group as usual. `null` when a quote is never closed.
 */
export function commandWords(line: string, addressAt = 0): string[] | null {
  const words: string[] = [];
  let word = "";
  let started = false;
  let quote: "'" | '"' | null = null;
  for (let i = 0; i < line.length; i++) {
    const c = line[i] ?? "";
    if (quote === "'") {
      if (c === "'") quote = null;
      else word += c;
    } else if (quote === '"') {
      const next = line[i + 1];
      if (c === "\\" && (next === '"' || next === "\\")) {
        word += next;
        i++;
      } else if (c === '"') quote = null;
      else word += c;
    } else if (!started && words.length === addressAt && /^https?:\/\//.test(line.slice(i))) {
      const address = line.slice(i).match(/^\S+/)?.[0] ?? "";
      words.push(address);
      i += address.length - 1;
    } else if (/\s/.test(c)) {
      if (started) words.push(word);
      word = "";
      started = false;
    } else if (c === "'" || c === '"') {
      quote = c;
      started = true;
    } else {
      word += c;
      started = true;
    }
  }
  if (quote) return null;
  if (started) words.push(word);
  return words;
}

/** The user's own MCP servers (ADR 0062, signing in to them: ADR 0098). */
export type ConnectorsClient = Pick<
  GatewayClient,
  | "connectors"
  | "checkConnector"
  | "addConnector"
  | "recheckConnector"
  | "removeConnector"
  | "startConnectorSignIn"
  | "signInAgainConnector"
  | "connectorSignIn"
  | "cancelConnectorSignIn"
>;

/** Turning a user server's tools on or off (ADR 0062); the terminal has it. */
export type ConnectorToolsClient = Pick<GatewayClient, "setConnectorTool">;

export interface ConnectorSignInOptions extends WaitOptions {
  /** Open the sign-in page in the user's browser (optional: the link is shown as well). */
  open?(url: string): void | Promise<void>;
  /** Show the link while waiting. */
  waiting?(url: string): void;
}

export type ConnectorSignInResult =
  | { ok: true; loginId: string; preview: ConnectorPreview | null }
  | { ok: false; text: string; cancelled?: true };

/**
 * Sign in to an MCP server (ADR 0098) from any surface: start, open the browser, then poll until
 * the gateway has the tokens and the server's tools. Never throws: the result says what happened.
 */
export async function signInToConnector(
  client: Pick<ConnectorsClient, "connectorSignIn"> &
    Partial<Pick<ConnectorsClient, "cancelConnectorSignIn">>,
  start: () => Promise<ConnectorSignInStart>,
  options: ConnectorSignInOptions = {},
): Promise<ConnectorSignInResult> {
  try {
    const { login_id, url } = await start();
    try {
      await options.open?.(url);
    } catch {
      // No browser could be opened: the link shown below still works.
    }
    options.waiting?.(url);
    const waited = await waitForSignIn(
      {
        again: "Start again.",
        look: () => client.connectorSignIn(login_id),
        cancel: async () => client.cancelConnectorSignIn?.(login_id),
      },
      options,
    );
    if (!waited.ok) return waited;
    return { ok: true, loginId: login_id, preview: waited.attempt.preview };
  } catch (e: unknown) {
    return { ok: false, text: reasonOf(e) };
  }
}

/** What the user approved for this session in a chat, and revoking it (ADR 0049). */
export type ApprovalsClient = Pick<GatewayClient, "sessionApprovals" | "revokeSessionApproval">;

/** Listing and tidying past chats (#38): not every surface has these yet. */
export type ChatsClient = Pick<
  GatewayClient,
  | "conversations"
  | "renameConversation"
  | "deleteConversation"
  | "mainChat"
  | "pinConversation"
  | "forkConversation"
  | "exportConversation"
  | "searchConversations"
>;

/** The trash (ADR 0018): chats deleted, and bringing one back. */
export type TrashClient = Pick<
  GatewayClient,
  "trashedConversations" | "restoreConversation" | "deleteForever" | "emptyTrash"
>;

/** Reminders, scheduled tasks (spec §9.3) and watches (§9.4): the ones to come, cancelling,
 * turning a watch on after a check, live arrivals. */
export type ScheduleClient = Pick<
  GatewayClient,
  | "scheduled"
  | "cancelScheduled"
  | "brief"
  | "draftReplies"
  | "setDraftReplies"
  | "events"
  | "watches"
  | "checkWatch"
  | "enableWatch"
  | "cancelWatch"
>;

/** How full a chat is (EZ-12). Optional: without it a chat opens with no meter until it replies. */
export type ContextClient = Pick<GatewayClient, "context">;

/** Helpers (spec §9.5): long work handed to child agents, each in its own chat. */
export type HelpersClient = Pick<GatewayClient, "helpers" | "stopHelper" | "conversationHelpers">;

/** Workflows (spec §9.6): plans in code, their runs step by step, starting and stopping one. */
export type WorkflowsClient = Pick<
  GatewayClient,
  | "workflows"
  | "startWorkflow"
  | "workflowRuns"
  | "workflowRun"
  | "stopWorkflowRun"
  | "conversationWorkflows"
>;

/** What Enzo remembers (spec §6.2): seeing it and forgetting a part of it. */
export type MemoryClient = Pick<
  GatewayClient,
  "memories" | "forgetMemory" | "setMemoryQuiet" | "setMemoryAlways"
>;

/** The user's discretion rules (spec §12.5): seeing them and lifting one. */
export type PrivacyClient = Pick<GatewayClient, "privacyRules" | "removePrivacyRule">;
export type ProjectsClient = Pick<GatewayClient, "projects" | "grantProject" | "revokeProject">;
/** Images attached to messages (ADR 0033): each is kept by the gateway first, then sent by id. */
export type ImagesClient = Pick<GatewayClient, "uploadImage">;

/** Files a reply made (ADR 0038): saving one from the user's Enzo folder. */
export type FilesClient = Pick<GatewayClient, "file">;

/** Images kept earlier, read back by id to show the pictures of a chat opened again. */
export type StoredImagesClient = Pick<GatewayClient, "image">;

/** The Library (spec §10.2, ADR 0042): what the user keeps, and documents they drop in. */
export type LibraryClient = Pick<
  GatewayClient,
  | "library"
  | "keepInLibrary"
  | "libraryText"
  | "removeFromLibrary"
  | "uploadDocument"
  | "file"
  | "findFiles"
>;

/** Things to do some day: the user's own and Enzo's suggestions (ADR 0059). */
export type IdeasClient = Pick<GatewayClient, "ideas" | "addIdea" | "closeIdea">;

/** The user's goals (spec §6.4): the open ones and the closed ones, with their evidence. */
export type GoalsClient = Pick<GatewayClient, "goals">;

/** Images and videos: today's spending and the daily limit (ADR 0045). */
export type MediaClient = Pick<GatewayClient, "media" | "setMediaLimit">;

/** The people in the user's life and what they track (spec §6.4, ADR 0036). */
export type PeopleClient = Pick<GatewayClient, "people" | "person" | "tracked">;

/** How a step went: running now, done, failed, not run (declined, moved on) or stopped. */
export type StepStatus = "running" | "ok" | "failed" | "skipped" | "stopped";

/** A message the user sent while Enzo works, and Enzo has not started on (ADR 0117). */
export interface WaitingItem extends WaitingMessage {
  /** Why Enzo does not have it: its words are still only in this app. */
  unsent?: string;
}

/** When a waiting message goes, in plain words. */
export function waitingWords(
  item: Pick<WaitingItem, "later" | "unsent">,
  streaming = true,
): string {
  if (item.unsent) return `Not sent: ${item.unsent}`;
  if (!streaming) return "Goes after you answer";
  return item.later ? "Goes when Enzo is done" : "Joins this job after its current step";
}

/** Said under a message that joined a job while Enzo worked on it. */
export const JOINED = "Enzo got this while working";

export interface ChatItem {
  /** A step is one thing Enzo did for the reply, in plain words: "Reading plan.md" (#40). */
  role: "user" | "assistant" | "notice" | "step";
  text: string;
  /** For a message sent from this window: the id it went with (sent again, it never runs twice). */
  id?: string;
  /** For a user message: Enzo got it while working on what was asked before (ADR 0117). */
  joined?: true;
  /** For a step: the tool call it was, how it went, and how long it took. */
  callId?: string;
  /** For a step of a tool a surface draws the result of (`make_panel`): which one. */
  tool?: string;
  status?: StepStatus;
  ms?: number;
  /** For a user message: when it was sent (ISO time). */
  at?: string;
  /** For the last item of a turn: what the reply used and how long it took (#49). */
  stats?: ReplyStats;
  /** The brain that wrote this reply (live replies; stored history does not record it). */
  by?: string;
  /** For a notice about a failed turn: why, so each surface can say what to do. */
  failure?: string;
  /** A message of the user's that the gateway did not accept (it never reached Enzo). */
  unsent?: true;
  /**
   * What a notice offers:
   * send the message that did not go through again once Enzo is reachable (#44).
   */
  offer?: "resend";
  /** A notice that is a reminder the user set, arriving (spec §9.3). */
  reminder?: true;
  /** For a user message: the ids of the images that went with it (shown as "[image]"). */
  images?: string[];
  /** A workflow run's result, shown as a reply under the line saying the run finished. */
  run?: number;
  /** For the last item of a turn: the files the turn made, ready to open or save (ADR 0038). */
  files?: DeliveredFile[];
  /** For the last item of a turn: the cards it showed (options, products, an agenda; ADR 0042). */
  cards?: Card[];
  /** For a reply: the prices it gave that nothing Enzo read holds (spec §14, ADR 0079). */
  unchecked?: string[];
  /** For a reply: where results Enzo never keeps came from, shown right under it (ADR 0080). */
  sources?: Source[];
  /** For a reply: the memories and past chats it was written with (ADR 0084). */
  used?: Used;
}

/** The tools whose result a surface draws itself (a panel preview): their steps name the tool. */
const DRAWN_TOOLS = new Set(["make_panel"]);
const drawn = (tool: string | undefined): { tool?: string } =>
  tool && DRAWN_TOOLS.has(tool) ? { tool } : {};

/** A file's size in plain words: "812 bytes", "4.2 KB", "1.3 MB". */
export function fileSize(bytes: number): string {
  if (bytes < 1000) return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  if (bytes < 1_000_000) return `${(bytes / 1000).toFixed(1)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}

/** How a user message reads in the chat: its words, then "[image]" for each image the words do
 * not already name with an "[Image N]" tag (the terminal puts tags in the text). */
export function userText(item: Pick<ChatItem, "text" | "images">): string {
  const count = item.images?.length ?? 0;
  const tagged = item.text.match(/\[Image \d+\]/g)?.length ?? 0;
  const extra = Array.from({ length: Math.max(0, count - tagged) }, () => "[image]");
  return [item.text, ...extra].filter(Boolean).join(item.text ? "\n" : " ");
}

/**
 * Whether the chat's model can see images: the pinned model, or (a tier, or automatic) any
 * connected one that can. The gateway checks again before sending and says why it can't.
 */
export function canSeeImages(state: Pick<ChatState, "brains" | "brain">): boolean {
  const pinned = state.brains.find((b) => b.name === state.brain);
  if (pinned) return pinned.vision === true;
  return state.brains.some(
    (b) => b.available && b.vision === true && (!state.brain || b.tier === state.brain),
  );
}

/** The facts behind one reply (#49). */
export interface ReplyStats {
  usage: Usage;
  /** Live replies only: from sending to the first word, and to the end, as the user waited. */
  firstWordMs?: number;
  totalMs?: number;
}

export const NO_USAGE: Usage = {
  input_tokens: 0,
  output_tokens: 0,
  cached_input_tokens: 0,
  calls: 0,
  cost_usd: 0,
  plan: false,
  models: [],
  model_ms: 0,
  started_at: null,
};

/** Two usages together: an unknown cost stays unknown, never counted as zero. */
export function addUsage(a: Usage, b: Usage): Usage {
  return {
    input_tokens: a.input_tokens + b.input_tokens,
    output_tokens: a.output_tokens + b.output_tokens,
    cached_input_tokens: a.cached_input_tokens + b.cached_input_tokens,
    calls: a.calls + b.calls,
    cost_usd: a.cost_usd === null || b.cost_usd === null ? null : a.cost_usd + b.cost_usd,
    plan: a.plan || b.plan,
    models: [...a.models, ...b.models.filter((m) => !a.models.includes(m))],
    model_ms: a.model_ms + b.model_ms,
    started_at: a.started_at ?? b.started_at,
  };
}

export interface PendingApproval {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string | null;
  detail: string | null;
  /** Private details the action includes ("This includes a health detail: …", ADR 0029). */
  privacy: string[];
  /** What "Approve for this session" also covers ("pytest in ~/code/calc"); null: the card
   * offers it disabled, because this action asks every time (ADR 0049). */
  session?: string | null;
  /** Why it asks every time, when `session` is null: "deletes", "sends something". */
  alwaysAsks?: string | null;
  /** A one-time sign-in card (reference-app gap 2): the card asks for a username and password. */
  login?: { site: string | null; usernameHint: string | null } | null;
}

/** What the user typed on a one-time sign-in card. Sent to the gateway, never into the chat. */
export interface TypedSignIn {
  username: string;
  password: string;
}

/** The sign-in part of a card as the gateway sends it, in the app's words. */
export function loginOf(
  login: { site: string | null; username_hint: string | null } | null | undefined,
): { site: string | null; usernameHint: string | null } | null {
  return login ? { site: login.site, usernameHint: login.username_hint } : null;
}

/** The session choice on a card: its label, and whether it can be picked (ADR 0049). */
export function sessionChoice(a: PendingApproval): { label: string; enabled: boolean } {
  if (a.session) return { label: `Approve for this session: ${a.session}`, enabled: true };
  const why = a.alwaysAsks ?? "Enzo asks every time for this kind of action";
  return { label: `For this session: not available, always asks (${why})`, enabled: false };
}

/** What the approval card says: the tool's plain description, never a bare tool name (§10.3).
 * Shown exactly (`showExactly`): blank lines or spaces can't push a command's end out of sight. */
export function describeApproval(a: PendingApproval): string {
  return showExactly(a.summary ?? `Run "${a.tool.replaceAll("_", " ")}"`);
}

/** Characters a terminal or a page draws as nothing, or that reorder the text around them:
 * control characters (not tab or newline), zero-width and direction marks, line separators. */
const HIDDEN =
  // biome-ignore lint/suspicious/noControlCharactersInRegex: matching them is the point
  /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b-\u200f\u2028\u2029\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/g;

/** The most characters a card's action shows; longer, its start and its end show, with how
 * much is between them (the end is where a padded command hides what it really does). */
export const SHOWN_CHARS = 600;

/**
 * Text for an approval card that hides nothing (security review L7): a run of blank lines or of
 * spaces is shown as one mark with its count, a hidden or reordering character as its code, and
 * a long text as its start and its end. The card's yes covers the exact text; this only keeps
 * all of it in view.
 */
export function showExactly(text: string, max: number = SHOWN_CHARS): string {
  let shown = text
    .replace(/\r/g, "␍")
    .replace(
      HIDDEN,
      (c) => `⟨U+${(c.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}⟩`,
    )
    .replace(
      /(?:[ \t]*\n){3,}/g,
      (run) => `\n⟨${(run.match(/\n/g)?.length ?? 1) - 1} blank lines⟩\n`,
    )
    .replace(/[ \t]{4,}/g, (run) => ` ⟨${run.length} spaces⟩ `);
  if (shown.length > max) {
    const head = Math.floor((max * 2) / 3);
    const tail = max - head;
    const between = shown.length - head - tail;
    shown = `${shown.slice(0, head)} ⟨… ${between} more characters …⟩ ${shown.slice(-tail)}`;
  }
  return shown;
}

export interface ChatState {
  status: "connecting" | "ready" | "streaming" | "offline";
  error: string | null;
  conversationId: string | null;
  /** The chat's name: set by the gateway from its first message, or renamed by the user. */
  title: string | null;
  brains: Brain[];
  brain: string | null;
  items: ChatItem[];
  draft: string; // the assistant reply as it streams in
  working: number; // steps running right now
  /** The gateway answers. False while it can't be reached; clients keep checking (#44). */
  online: boolean;
  /** Offline because the gateway answered but refused this app's token (401), so waiting
   * will not help: the app has to start again with the right token. */
  refused: boolean;
  approvals: PendingApproval[];
  lastCost: number | null | undefined; // undefined: no turn yet; null: unknown
  /** The last reply was paid by the user's ChatGPT plan (shown instead of a price). */
  lastPlan: boolean;
  /** Everything this chat used: from the gateway when it opens, then each reply added. */
  totals: Usage;
  /** When the running turn started and its first word arrived (ms since 1970), for timing. */
  turnStartedAt: number | null;
  firstWordAt: number | null;
  /** The site Enzo is using the browser on for this chat right now; null when it is not. */
  browser: string | null;
  /** The app Enzo is using on the computer for this chat right now; null when it is not. */
  computer: string | null;
  /** A temporary chat: Enzo learns nothing from it and deletes it later (EZ-09, ADR 0065). */
  temporary: boolean;
  /** The user's main chat (ADR 0059). */
  pinned: boolean;
  /** How full the chat is before its next message (EZ-12); null: not known yet. */
  context: ContextUse | null;
  /** What the user sent and Enzo has not started on, in the order it goes (ADR 0117). */
  waiting: WaitingItem[];
}

/** The line every surface shows above a temporary chat (ADR 0065). */
export const TEMPORARY_SIGN =
  "Temporary chat: Enzo won't remember it, and deletes it 7 days after the last message.";

/** The sign every surface shows while Enzo uses the computer (ADR 0035). */
export function computerSign(app: string): string {
  return `Enzo is using your computer: ${app}`;
}

/** The sign every surface shows while Enzo drives the browser (ADR 0027). */
export function browserSign(site: string): string {
  return `Enzo is using your browser: ${site}`;
}

export const initialState: ChatState = {
  status: "connecting",
  error: null,
  conversationId: null,
  title: null,
  brains: [],
  brain: null,
  items: [],
  draft: "",
  working: 0,
  online: true,
  refused: false,
  approvals: [],
  lastCost: undefined,
  lastPlan: false,
  totals: NO_USAGE,
  turnStartedAt: null,
  firstWordAt: null,
  browser: null,
  computer: null,
  temporary: false,
  pinned: false,
  context: null,
  waiting: [],
};

export type ChatAction =
  | {
      type: "connected";
      /** Null: a fresh chat, created when its first message is sent. */
      conversationId: string | null;
      title?: string | null;
      brains: Brain[];
      brain: string | null;
      items: ChatItem[];
      /** Cards still open in this chat (a reopened app shows them, #39). */
      approvals?: PendingApproval[];
      waiting?: WaitingItem[];
      /** What this chat used before it was opened here. */
      totals?: Usage;
      temporary?: boolean;
      pinned?: boolean;
      context?: ContextUse | null;
      /** The site its open browser task is on. */
      browser?: string | null;
    }
  | { type: "offline"; error: string; refused?: boolean }
  /** A fresh chat was created by its first message. */
  | { type: "created"; conversationId: string }
  | { type: "renamed"; title: string }
  /** This chat was made the main one, or another was (ADR 0059). */
  | { type: "pinned"; pinned: boolean }
  /** A temporary chat was kept: an ordinary chat from now on. */
  | { type: "kept" }
  /** The gateway stopped answering mid-session, or answers again. */
  | { type: "gateway"; online: boolean }
  | { type: "unsent"; reason: "failed" | "unreachable"; message?: string }
  | { type: "taken_back"; id: string }
  | { type: "stream_lost" }
  /** `at`: when (ms since 1970), so the chat can say how long replies took. */
  | { type: "user_sent"; text: string; at?: number; images?: string[]; id?: string }
  /** What waits in this chat now. */
  | { type: "waiting"; chat: string | null; waiting: WaitingItem[] }
  | { type: "resuming"; at?: number }
  | { type: "brain_chosen"; brain: string | null }
  | { type: "brains_loaded"; brains: Brain[] }
  /** `session`: approved for this session too (ADR 0049). */
  | { type: "approval_decided"; id: string; approved: boolean; session?: boolean }
  /** `chat`: the chat the stream belongs to; ignored once another chat is on screen. */
  | { type: "event"; event: AgentEvent; at?: number; chat?: string | null }
  | { type: "scheduled"; text: string }
  /** A line about a helper (it finished, waits for approval, was stopped). */
  | { type: "notice"; text: string }
  /** A line about a workflow run; a finished run's result is shown under it. */
  | { type: "workflow"; text: string; run: number; result: string | null }
  /** The daily brief arrived while a reply streams, or in another chat (ADR 0053). */
  | { type: "brief"; text: string; late: boolean; due: string };

export const LOST =
  "Lost the connection to Enzo mid-reply. What arrived is kept above; Enzo goes on, and the rest shows here once it can be reached.";
/** Said when a message could not be sent because the gateway did not answer at all (#44). */
export const UNREACHABLE = "Not sent: Enzo can't be reached right now.";
export const BACK_ONLINE = "Connected to Enzo again.";
/** Said where older messages were summarized (the gateway's words for it, spec §5.2). */
export const SUMMARIZED =
  "Older messages were summarized to keep this chat fast. Nothing is deleted: the whole chat stays here.";

/** Steps still running when a turn ends early did not finish. */
function stopSteps(items: ChatItem[]): ChatItem[] {
  return items.map((i) => (i.status === "running" ? { ...i, status: "stopped" } : i));
}

/** The mark before a step line (a terminal animates the running one instead). */
export const STEP_MARK: Record<StepStatus, string> = {
  running: "•",
  ok: "✓",
  failed: "✗",
  skipped: "–",
  stopped: "■",
};

const STEP_NOTE: Record<StepStatus, string> = {
  running: "",
  ok: "",
  failed: " · failed",
  skipped: " · not run",
  stopped: " · stopped",
};

/** A step's line, the same on every surface: "Reading plan.md…", "Editing plan.md · failed". */
export function stepLine(item: ChatItem): string {
  const status = item.status ?? "ok";
  return status === "running" ? `${item.text}…` : `${item.text}${stepNote(item)}`;
}

/** How a finished step went, after its words: " · failed", or "" when it went fine. */
export function stepNote(item: ChatItem): string {
  return STEP_NOTE[item.status ?? "ok"];
}

/** A finished call's status as the chat says it. */
function stepStatus(status: string): StepStatus {
  if (status === "ok") return "ok";
  // The user stopped it, or a crash cut it off and nobody knows how it ended: not a failure.
  if (status === "stopped" || status === "unknown") return "stopped";
  return status === "declined" || status === "not_run" ? "skipped" : "failed";
}

/** Words that streamed before a turn ended early are never thrown away (#46). */
function keepDraft(
  state: ChatState,
  items: ChatItem[],
  by?: string | null,
  unless?: string,
): ChatItem[] {
  const draft = state.draft.trim();
  if (draft && draft !== unless?.trim()) {
    items.push({ role: "assistant", text: state.draft, ...(by ? { by } : {}) });
  }
  return items;
}

const STOP_NOTICES: Record<string, string> = {
  approval_pending: "Waiting for your approval.",
  cancelled: "Stopped.",
};

/**
 * The items without the waiting line the latest pause added (none before the user's message),
 * and what else that line carried (the paused part's usage, files, cards), to stay in the chat.
 */
function withoutWaiting(items: ChatItem[]): [ChatItem[], Partial<ChatItem>] {
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i];
    if (!item || item.role === "user") break;
    if (item.role === "notice" && item.text === STOP_NOTICES.approval_pending) {
      const { role: _role, text: _text, ...carried } = item;
      return [[...items.slice(0, i), ...items.slice(i + 1)], carried];
    }
  }
  return [items, {}];
}

export function reduce(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "connected": {
      // Also how a new chat starts: nothing from the previous conversation carries over. A
      // reminder that arrived while the app was still opening its chat is kept, not lost.
      const early = state.status === "connecting" ? state.items.filter((i) => i.reminder) : [];
      // Reading the same chat again (a feed item of it) keeps what never reached the gateway:
      // it is nowhere else, not in the saved chat and not in the message box (#102).
      const unsent =
        action.conversationId === state.conversationId ? state.items.filter((i) => i.unsent) : [];
      return {
        ...state,
        status: "ready",
        error: null,
        conversationId: action.conversationId,
        title: action.title ?? null,
        brains: action.brains,
        brain: action.brain,
        items: [...action.items, ...early, ...unsent],
        draft: "",
        working: 0,
        online: true,
        refused: false,
        approvals: action.approvals ?? [],
        lastCost: undefined,
        lastPlan: false,
        totals: action.totals ?? NO_USAGE,
        turnStartedAt: null,
        firstWordAt: null,
        browser: action.browser ?? null,
        computer: null,
        temporary: action.temporary ?? false,
        pinned: action.pinned ?? false,
        context: action.context ?? null,
        waiting: action.waiting ?? [],
      };
    }
    case "created":
      return { ...state, conversationId: action.conversationId };
    case "pinned":
      return { ...state, pinned: action.pinned };
    case "renamed":
      return { ...state, title: action.title };
    case "kept":
      return { ...state, temporary: false };
    case "offline":
      return {
        ...state,
        status: "offline",
        online: false,
        refused: action.refused ?? false,
        error: action.error,
        draft: "",
        working: 0,
      };
    case "gateway": {
      if (action.online === state.online) return state;
      if (!action.online) return { ...state, online: false };
      // Back: if a message did not go through, offer to send it again.
      const unsent = state.items.some((i) => i.unsent);
      const notice: ChatItem = unsent
        ? { role: "notice", text: BACK_ONLINE, offer: "resend" }
        : { role: "notice", text: BACK_ONLINE };
      return { ...state, online: true, items: [...state.items, notice] };
    }
    case "user_sent": {
      // Sending a message instead of answering a card means "not this": the gateway closes it
      // as not run (#39), and the chat says so.
      const skipped = state.approvals.map(movedOn);
      const sent: ChatItem = {
        role: "user",
        text: action.text,
        ...(action.id ? { id: action.id } : {}),
        ...(action.at === undefined ? {} : { at: new Date(action.at).toISOString() }),
        ...(action.images?.length ? { images: action.images } : {}),
      };
      return {
        ...state,
        status: "streaming",
        error: null,
        approvals: [],
        // A browser task still waiting for a yes ends with a new message (the gateway closes it).
        browser: null,
        computer: null,
        items: [...state.items, ...skipped, sent],
        turnStartedAt: action.at ?? null,
        firstWordAt: null,
      };
    }
    case "unsent": {
      // The message never reached Enzo: mark it, and say why in plain words (#46).
      const items = [...state.items];
      const last = items.findLastIndex((i) => i.role === "user");
      if (last >= 0) items[last] = { ...(items[last] as ChatItem), unsent: true };
      const why =
        action.reason === "unreachable"
          ? UNREACHABLE
          : `Not sent: ${action.message ?? "the gateway did not answer"}.`;
      items.push({ role: "notice", text: why });
      return {
        ...state,
        status: "ready",
        draft: "",
        working: 0,
        items,
        online: action.reason === "unreachable" ? false : state.online,
      };
    }
    case "taken_back":
      // Enzo refused it: it waits by the message box with the reason, its words and images kept.
      return {
        ...state,
        status: "ready",
        draft: "",
        working: 0,
        items: state.items.filter((i) => i.role !== "user" || i.id !== action.id),
      };
    case "stream_lost": {
      const items = keepDraft(state, stopSteps(state.items));
      items.push({ role: "notice", text: LOST });
      return { ...state, status: "ready", draft: "", working: 0, items };
    }
    case "waiting":
      // Null: for a chat that is being made.
      return action.chat === null || action.chat === state.conversationId
        ? { ...state, waiting: action.waiting }
        : state;
    case "resuming":
      return {
        ...state,
        status: "streaming",
        error: null,
        turnStartedAt: action.at ?? null,
        firstWordAt: null,
      };
    case "brain_chosen":
      return { ...state, brain: action.brain };
    case "brains_loaded":
      return { ...state, brains: action.brains };
    case "approval_decided": {
      // The card goes; a line in the chat keeps what the user decided (spec §15.4).
      const decided = state.approvals.find((a) => a.id === action.id);
      const open = state.approvals.filter((a) => a.id !== action.id);
      // Once no card is open, Enzo no longer waits: the pause's own line goes, and the line
      // saying what the user decided takes what it carried.
      const [before, carried] = open.length ? [state.items, {}] : withoutWaiting(state.items);
      const items: ChatItem[] = decided
        ? [
            ...before,
            {
              ...carried,
              role: "notice",
              text:
                action.session && decided.session
                  ? `Approved for this session: ${decided.session}`
                  : `${action.approved ? "Approved" : "Declined"}: ${describeApproval(decided)}`,
            },
          ]
        : state.items;
      return { ...state, items, approvals: open };
    }
    case "scheduled":
      // Shown where the user is now: it is about them, whichever chat it was set in.
      return { ...state, items: [...state.items, scheduledItem(action.text)] };
    case "notice":
      return { ...state, items: [...state.items, { role: "notice", text: action.text }] };
    case "workflow":
      return { ...state, items: [...state.items, ...workflowItems(action)] };
    case "brief":
      return { ...state, items: [...state.items, ...briefItems(action)] };
    case "event":
      // A stream for a chat that is no longer on screen (the user opened another) says nothing.
      if (action.chat && action.chat !== state.conversationId) return state;
      return onEvent(state, action.event, action.at);
  }
}

/** A card the user wrote past instead of answering. */
const movedOn = (a: PendingApproval): ChatItem => ({
  role: "notice",
  text: `Not approved: ${describeApproval(a)} (you sent a new message)`,
});

/** What a turn was asked, as the chat keeps it. */
function asked(event: AgentEvent & { type: "began" }): StoredMessage {
  return {
    role: "user",
    parts: [
      { type: "text", text: event.text },
      ...event.images.map((id) => ({ type: "image" as const, id })),
    ],
    ...(event.origin === "user" ? {} : { origin: event.origin as StoredMessage["origin"] }),
  } as StoredMessage;
}

function onEvent(state: ChatState, event: AgentEvent, at?: number): ChatState {
  switch (event.type) {
    case "browser":
      return { ...state, browser: event.site };
    case "computer":
      return { ...state, computer: event.app };
    case "text":
      // Chunks carry their own spacing (even mid-word): join them exactly as they arrive.
      return {
        ...state,
        draft: state.draft + event.text,
        firstWordAt: state.firstWordAt ?? at ?? null,
      };
    case "unsaid":
      return { ...state, draft: "" };
    case "tool_started": {
      // Words written before this step stay above it, in the order they happened.
      const items = keepDraft(state, [...state.items]);
      items.push({
        role: "step",
        text: event.label,
        callId: event.id,
        ...drawn(event.tool),
        status: "running",
      });
      return { ...state, items, draft: "", working: state.working + 1 };
    }
    case "tool_finished": {
      const status = stepStatus(event.status);
      const index = state.items.findIndex((i) => i.role === "step" && i.callId === event.id);
      if (index < 0) {
        // A call that never started: declined (the chat already says so) or not checkable.
        if (event.status === "declined") return state;
        const step: ChatItem = {
          role: "step",
          text: event.label,
          callId: event.id,
          ...drawn(event.tool),
          status,
        };
        return { ...state, items: [...state.items, step] };
      }
      const items = [...state.items];
      items[index] = { ...(items[index] as ChatItem), status, ms: event.latency_ms };
      return { ...state, items, working: Math.max(0, state.working - 1) };
    }
    case "approval_needed": {
      const { id, tool, summary, detail, privacy } = event;
      const session = event.session ?? null;
      const alwaysAsks = event.always_asks ?? null;
      const login = loginOf(event.login);
      return {
        ...state,
        approvals: [
          ...state.approvals,
          {
            id,
            tool,
            arguments: event.arguments,
            summary,
            detail,
            privacy,
            session,
            alwaysAsks,
            login,
          },
        ],
      };
    }
    case "session_approved": {
      // The step after this runs without a card: the chat says which approval covered it.
      const items = keepDraft(state, [...state.items]);
      items.push({ role: "notice", text: `Approved for this session: ${event.words}` });
      return { ...state, items, draft: "" };
    }
    case "done": {
      const notice = STOP_NOTICES[event.stop];
      const answer = event.stop === "final_answer";
      // Words that streamed before the turn stopped early stay, before the reason it stopped.
      const items = answer
        ? stopSteps(state.items)
        : keepDraft(state, stopSteps(state.items), event.brain, event.text);
      if (event.text && !notice) {
        items.push({
          role: answer ? "assistant" : "notice",
          text: event.text,
          ...(answer && event.brain ? { by: event.brain } : {}),
          ...(event.failure ? { failure: event.failure } : {}),
        });
      }
      if (notice) items.push({ role: "notice", text: notice });
      const last = items.at(-1);
      // Files the turn made go with the reply that ends it (spec §3 step 7, ADR 0038).
      // So do the cards it showed (spec §10.3, ADR 0042).
      const files = {
        ...(event.files?.length ? { files: event.files } : {}),
        ...(event.cards?.length ? { cards: event.cards } : {}),
        // And the prices it gave that nothing Enzo read holds (spec §14, ADR 0079).
        ...(event.unchecked?.length ? { unchecked: event.unchecked } : {}),
        // And where results Enzo never keeps came from (ADR 0080).
        ...(event.sources?.length ? { sources: event.sources } : {}),
        // And the memories and past chats it was written with (ADR 0084).
        ...(usedWords(event.used ?? undefined) ? { used: event.used as Used } : {}),
      };
      if (last && last.role !== "user")
        items[items.length - 1] = { ...last, stats: statsOf(state, event, at), ...files };
      else if (event.files?.length || event.cards?.length)
        items.push({ role: "assistant", text: "", ...files });
      return {
        ...state,
        status: "ready",
        items,
        draft: "",
        working: 0,
        lastCost: event.cost_usd,
        lastPlan: event.plan,
        totals: addUsage(state.totals, event.usage),
        // An older gateway sends none: the meter keeps what it showed.
        context: event.context === undefined ? state.context : event.context,
        turnStartedAt: null,
        firstWordAt: null,
        // The browser closes with the turn, unless a step waits for the user's yes on its page.
        browser: event.stop === "approval_pending" ? state.browser : null,
        computer: event.stop === "approval_pending" ? state.computer : null,
      };
    }
    case "began": {
      // Another window's message, one that waited, or a run of Enzo's own: this is its turn.
      const items = [...state.items];
      if (event.origin === "user" && state.approvals.length > 0) {
        for (const a of state.approvals) items.push(movedOn(a));
      }
      const sent = at === undefined ? {} : { at: new Date(at).toISOString() };
      for (const i of toItems([asked(event)]))
        items.push(i.role === "user" ? { ...i, ...sent } : i);
      const waiting = state.waiting.filter((w) => !event.messages.includes(w.id));
      return { ...state, items, waiting, approvals: [] };
    }
    case "joined": {
      const index = state.items.findIndex((i) => i.id === event.message);
      const waiting = state.waiting.filter((w) => w.id !== event.message);
      if (index >= 0) {
        const items = [...state.items];
        items[index] = { ...(items[index] as ChatItem), joined: true };
        return { ...state, items, waiting };
      }
      // Words written before it came stay above it, in the order they happened.
      const items = keepDraft(state, [...state.items]);
      items.push({
        role: "user",
        text: event.text,
        id: event.message,
        joined: true,
        ...(at === undefined ? {} : { at: new Date(at).toISOString() }),
        ...(event.images.length ? { images: event.images } : {}),
      });
      return { ...state, items, waiting, draft: "" };
    }
    case "taken_back": {
      // Taken back in another window before Enzo had it: it is not in this chat.
      const last = state.items.findLastIndex((i) => i.role === "user");
      return { ...state, status: "ready", items: state.items.filter((_, n) => n !== last) };
    }
    case "answered":
      return { ...state, status: "ready" }; // the reply is in the chat, which is read again
    case "ai_away":
      // Sent at each new wait: said once, for as long as nothing else happened.
      if (state.items.at(-1)?.text === event.text) return state;
      return { ...state, items: [...state.items, { role: "notice", text: event.text }] };
    case "compacted":
      // Before the reply: older messages were summarized (or could not be) for this reply.
      return { ...state, items: [...state.items, { role: "notice", text: event.text }] };
    case "error":
      return {
        ...state,
        status: "ready",
        items: stopSteps(state.items),
        draft: "",
        working: 0,
        error: event.message,
        browser: null,
        computer: null,
      };
  }
}

function statsOf(state: ChatState, event: { usage: Usage }, at?: number): ReplyStats {
  const started = state.turnStartedAt;
  if (started === null || at === undefined) return { usage: event.usage };
  const stats: ReplyStats = { usage: event.usage, totalMs: at - started };
  if (state.firstWordAt !== null) stats.firstWordMs = state.firstWordAt - started;
  return stats;
}

/** Said for a stored step the gateway could not put into words. */
export const SOME_STEP = "Working on a step";

/**
 * Stored transcript → the chat as it looked live: words, and each step Enzo took in plain words.
 * Tool names, arguments and results stay out of the chat (spec §10.3).
 */
/** A reminder or a task's report, as the chat shows it: "⏰ Reminder: Call mom". */
export const scheduledItem = (text: string): ChatItem => ({
  role: "notice",
  text: text.startsWith(WATCH_ICON) ? text : `⏰ ${text}`,
  reminder: true,
});

/** A watch's report or stop starts with this (spec §9.4), not the clock of a schedule. */
export const WATCH_ICON = "👀";

/** The daily brief starts with this (ADR 0053). */
export const BRIEF_ICON = "🌅";

/** "🌅 Daily brief", with a note when it came late (Enzo was not running at its time). */
function briefLine(n: { late: boolean; due: string }): string {
  return `${BRIEF_ICON} Daily brief${n.late ? ` (late: due ${n.due}, Enzo wasn't running)` : ""}`;
}

/** The daily brief in a chat: a line saying what it is, then the brief itself as a reply. */
export function briefItems(n: { text: string; late: boolean; due: string }): ChatItem[] {
  return [
    { role: "notice", text: briefLine(n), reminder: true },
    { role: "assistant", text: n.text, by: "daily brief" },
  ];
}

/** A line about a workflow run, and a finished run's result as a reply under it (spec §9.6). */
export function workflowItems(n: Pick<WorkflowNotice, "text" | "run" | "result">): ChatItem[] {
  const line: ChatItem = { role: "notice", text: n.text };
  if (!n.result) return [line];
  return [line, { role: "assistant", text: n.result, by: `workflow run #${n.run}`, run: n.run }];
}

/** What a live event says in the chat on screen; null when it should not interrupt. */
export function eventText(event: GatewayEvent): string | null {
  if (event.kind === "chat") return null; // the chat on screen follows it itself
  if (event.kind === "panel") return null; // Home redraws; the chat has nothing to say
  if (event.kind === "helper" || event.kind === "workflow") return event.words;
  if (event.kind === "reminder") return `Reminder: ${event.words}`;
  if (event.kind === "watch") return `${WATCH_ICON} ${event.words}`;
  if (event.kind === "brief") return `${BRIEF_ICON} Daily brief: ${event.words}`;
  return event.outcome === "quiet" ? null : event.words;
}

/** What a reminder or task report says in a chat's timeline; null for a quiet run. */
export function noticeText(
  n: Pick<ScheduledNotice, "kind" | "task" | "text" | "late" | "due" | "outcome">,
): string | null {
  if (n.kind === "reminder") {
    return `Reminder: ${n.late ? `${n.text} (late: due ${n.due}, Enzo wasn't running)` : n.text}`;
  }
  if (n.kind === "watch") return `${WATCH_ICON} ${n.text}`; // the gateway words it whole
  if (n.kind === "brief") {
    // Its first line ("Fri 5 Dec: 3 events, …"): the whole brief is a reply under the line.
    return `${briefLine(n)}: ${n.text.split("\n", 1)[0] ?? ""}`;
  }
  const what = n.task ?? "Scheduled task";
  switch (n.outcome) {
    case "quiet":
      return null; // "not yet": in the task's own chat, never in this one
    case "finished":
      return `${what}: ${n.text} Done: it stops now.`;
    case "needs_approval":
      return `${what}: it waits for your approval in its own chat.`;
    case "failed":
      return `${what}: the run failed. ${n.text}`;
    default:
      return `${what}: ${n.text}`;
  }
}

/** Where a chat can be forked (EZ-13): each message the user typed, newest first, with how many
 * turns a fork from there keeps (that message's whole exchange included). */
export function forkPoints(messages: StoredMessage[]): { turns: number; text: string }[] {
  const points: { turns: number; text: string }[] = [];
  let turns = 0;
  for (const m of messages) {
    if (m.role !== "user") continue;
    turns += 1; // the gateway counts every user-role message as a turn, as compaction does
    if (m.origin) continue; // a scheduled run, a watch, a brief or a handoff: not typed
    const text = m.parts.find((p) => p.type === "text" && p.text)?.text ?? "";
    points.push({ turns, text: text.trim() || "(images only)" });
  }
  // The newest is "the whole chat": it takes what came after it too (a helper's report and
  // Enzo's review of it, a scheduled run).
  const newest = points.at(-1);
  if (newest) newest.turns = turns;
  return points.reverse();
}

export function toItems(
  messages: StoredMessage[],
  usage?: ConversationUsage | null,
  notices: ScheduledNotice[] = [],
  helpers: HelperNotice[] = [],
  workflows: WorkflowNotice[] = [],
): ChatItem[] {
  const results = new Map<string, StepStatus>();
  for (const m of messages) {
    for (const p of m.parts) {
      if (p.type === "tool_result" && p.call_id) results.set(p.call_id, storedStatus(p));
    }
  }
  const items: ChatItem[] = [];
  // Where each turn starts in `items`: a turn is a user message and everything until the next.
  const starts: number[] = [];
  // Reminders and task reports sit where they arrived: after that many of the chat's messages.
  const arrive = (n: ScheduledNotice) => {
    if (n.kind === "brief") {
      items.push(...briefItems(n));
      return;
    }
    const text = noticeText(n);
    if (text) items.push(scheduledItem(text));
  };
  // Lines about helpers sit where they arrived, the same way.
  const helped = (n: HelperNotice) => items.push({ role: "notice", text: n.text });
  // Lines about workflow runs too, with a finished run's result under its line.
  const ran = (n: WorkflowNotice) => items.push(...workflowItems(n));
  messages.forEach((m, index) => {
    for (const n of notices) if (n.after === index) arrive(n);
    for (const n of helpers) if (n.after === index) helped(n);
    for (const n of workflows) if (n.after === index) ran(n);
    // Where older messages were summarized for the model: the chat still shows them all.
    if (m.summarized) items.push({ role: "notice", text: SUMMARIZED });
    addMessage(m);
  });
  for (const n of notices) if (n.after >= messages.length) arrive(n);
  for (const n of helpers) if (n.after >= messages.length) helped(n);
  for (const n of workflows) if (n.after >= messages.length) ran(n);
  function addMessage(m: StoredMessage): void {
    if (m.role !== "user" && m.role !== "assistant") return;
    const texts = m.parts.filter((p) => p.type === "text" && p.text).map((p) => p.text as string);
    if (m.role === "user" && m.origin === "handoff") {
      // Enzo handing helpers' reports to itself: the line about the helper says it.
      starts.push(items.length);
      return;
    }
    if (m.role === "user" && m.origin === "signin") {
      // The message above, run again once the sign-in it waited for was done (ADR 0088).
      starts.push(items.length);
      items.push({ role: "notice", text: "Signed in. Carrying on with your request" });
      return;
    }
    if (m.role === "user" && m.origin === "brief") {
      // A helper's chat starts with the work it was given, not with something the user typed.
      starts.push(items.length);
      items.push({ role: "notice", text: `Helper's brief: ${texts[0] ?? ""}` });
      return;
    }
    if (m.role === "user" && m.origin === "watch") {
      // A watch saw a change and woke Enzo: what the user asked it to do then, not typing.
      starts.push(items.length);
      items.push({
        role: "notice",
        text: `${WATCH_ICON} Watch: ${texts[0] ?? ""}`,
        reminder: true,
      });
      return;
    }
    if (m.role === "user" && m.origin === "schedule") {
      // A scheduled task's run started this turn: show it as a run, not as the user typing.
      starts.push(items.length);
      items.push({ role: "notice", text: `⏰ Scheduled run: ${texts[0] ?? ""}`, reminder: true });
      return;
    }
    if (m.role === "user") {
      // The user's words are the first part (possibly empty when only images were sent); the
      // last text part is delivery context (time, device), not words.
      const first = m.parts[0];
      const text = first?.type === "text" ? (first.text ?? "") : "";
      const images = m.parts.filter((p) => p.type === "image" && p.id).map((p) => p.id as string);
      const sent = usage?.turns[starts.length]?.started_at;
      starts.push(items.length);
      if (text || images.length) {
        items.push({
          role: "user",
          text,
          ...(m.joined ? { joined: true as const } : {}),
          ...(sent ? { at: sent } : {}),
          ...(images.length ? { images } : {}),
        });
      }
      return;
    }
    const text = texts.join("");
    // The files the turn made ride on its reply, as they did live (ADR 0038).
    const files = {
      ...(m.files?.length ? { files: m.files } : {}),
      ...(m.cards?.length ? { cards: m.cards } : {}),
      ...(m.unchecked?.length ? { unchecked: m.unchecked } : {}),
      ...(m.sources?.length ? { sources: m.sources } : {}),
      ...(usedWords(m.used) && m.used ? { used: m.used } : {}),
    };
    if (text || m.files?.length || m.cards?.length)
      items.push({ role: "assistant", text, ...files });
    for (const p of m.parts) {
      // A call with no result yet is waiting for approval: its card shows it, not a step.
      const status = p.type === "tool_call" && p.id ? results.get(p.id) : undefined;
      if (status && p.id) {
        const step: ChatItem = { role: "step", text: p.label ?? SOME_STEP, callId: p.id, status };
        Object.assign(step, drawn(p.name));
        if (p.latency_ms !== undefined) step.ms = p.latency_ms;
        items.push(step);
      }
    }
  }
  // Each turn's facts go on its last reply, as they did live (#49).
  starts.forEach((start, turn) => {
    const used = usage?.turns[turn];
    const end = starts[turn + 1] ?? items.length;
    // A workflow run's result is not a reply of this turn: its facts are the run's.
    const at = items
      .slice(start, end)
      .findLastIndex((i) => i.role === "assistant" && i.run === undefined);
    if (used && at >= 0) {
      const item = items[start + at] as ChatItem;
      items[start + at] = { ...item, stats: { usage: used } };
    }
  });
  return items;
}

function storedStatus(result: StoredPart): StepStatus {
  if (!result.is_error) return "ok";
  try {
    const kind = (JSON.parse(result.content ?? "") as { error?: unknown }).error;
    return typeof kind === "string" ? stepStatus(kind) : "failed";
  } catch {
    return "failed";
  }
}

/** The last reply's cost. `plan`: the ChatGPT plan paid, so there is no per-token price. */
export function formatCost(cost: number | null | undefined, plan = false): string {
  if (cost === undefined) return "";
  if (plan) return cost === 0 ? "Using ChatGPT plan" : `${formatCost(cost)} + ChatGPT plan`;
  if (cost === null) return "cost unknown";
  if (cost === 0) return "no charge";
  return `cost $${cost < 0.01 ? cost.toFixed(4) : cost.toFixed(2)}`;
}
