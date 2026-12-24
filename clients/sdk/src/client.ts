import {
  type AgentEvent,
  type Card,
  type ContextUse,
  type DeliveredFile,
  type Source,
  toAgentEvent,
  type Usage,
  type Used,
} from "./events.ts";
import { parseSse } from "./sse.ts";

export interface Health {
  status: "ok";
  version: string;
  env: string;
}

export type Tier = "fast" | "balanced" | "powerful";
export const TIERS: readonly Tier[] = ["fast", "balanced", "powerful"];

export interface Brain {
  name: string;
  provider: string;
  model: string;
  priced: boolean;
  tier: Tier;
  /** Enzo's pick for this provider in this tier. */
  recommended: boolean;
  note: string | null;
  /** The provider is connected, so this model can answer now. */
  available: boolean;
  /** It can see images (older gateways leave it out: treat as false). */
  vision?: boolean;
}

/** How an image came to Enzo: pasted (or from the clipboard), or a file the user picked. */
export type ImageSource = "pasted" | "file";

/** An image the gateway kept (cleaned of its metadata), to send with a message by `id`. */
export interface UploadedImage {
  id: string;
  media_type: string;
  width: number;
  height: number;
  bytes: number;
  name: string | null;
  /** What was removed before it was kept: "EXIF", "GPS position", ... */
  stripped: string[];
}

/** A message of the user's that Enzo has not started on, in the order it goes (ADR 0117). */
export interface WaitingMessage {
  id: string;
  text: string;
  /** Ids of the images that go with it. */
  images: string[];
  /** When it was sent (ISO time). */
  since: string;
  /** It waits for the end of what Enzo does now, instead of joining it after the current step. */
  later: boolean;
}

export interface Conversation {
  id: string;
  kind: "main" | "side" | "external";
  title: string | null;
  brain: string | null;
  /** Approval cards still waiting for the user, so a reopened app shows them (#39). */
  pending_approvals?: ApprovalCard[];
  /** A reply is being written right now (another window, or one whose stream was lost). */
  running?: boolean;
  /** The turn that runs: what `live` follows, and what a Stop can name. */
  turn?: string | null;
  /** What the user sent and Enzo has not started on (ADR 0117). */
  waiting?: WaitingMessage[];
  /** The user's main chat (ADR 0059). */
  pinned?: boolean;
  /** Enzo learns nothing from it, never lists or finds it, and deletes it some days after its
   * last message, unless kept (EZ-09, ADR 0065). */
  temporary?: boolean;
  /** The site its open browser task is on, so a reopened app shows the browser again. */
  browser?: string | null;
}

/** One past chat in the list (#38). */
export interface ChatSummary {
  id: string;
  /** The first line of its first message, or the user's own name for it. */
  title: string | null;
  brain: string | null;
  created_at: string;
  last_active: string;
  /** How many messages the user sent in it. */
  messages: number;
  /** The user's main chat (ADR 0059): listed first, even before its first message. */
  pinned?: boolean;
}

/** How many chats were deleted for good. */
interface Erased {
  chats: number;
}

/** A chat in the trash (ADR 0018): kept, so it can be brought back. */
export interface TrashedChat extends ChatSummary {
  trashed_at: string;
}

/** A chat found by the user's own search (EZ-10, ADR 0070): each chat once, at its best exchange. */
export interface ChatFound {
  id: string;
  title: string | null;
  /** When the matching exchange happened. */
  when: string;
  /** The line that matched, as said ("You: …", "Enzo: …"), cut around the match. */
  line: string;
}

/** A file a message may name with "@" (ADR 0076). */
export interface FoundFile {
  /** What goes after "@": "Documents/plan.docx", or "~/code/app/src/main.py" in a project. */
  path: string;
  /** "Enzo folder", or the code project's name. */
  where: string;
}

export interface ChatSearch {
  results: ChatFound[];
  /** False: searched by words only (the search model is off or not ready yet). */
  by_meaning: boolean;
}

/** Something to do some day: the user's own idea, or Enzo's suggestion with why (ADR 0059). */
export interface Idea {
  id: number;
  text: string;
  /** Why Enzo suggests it; null for the user's own. */
  why: string | null;
  source: "user" | "enzo";
  status: "open" | "started" | "dismissed";
  created_at: string;
  closed_at: string | null;
  conversation_id: string | null;
}

/** One thing Enzo remembers about the user, with where it came from (spec §6.2). */
export interface Remembered {
  id: number;
  text: string;
  kind: "about" | "preference" | "person" | "decision" | "fact";
  /** Who or what it is about, when not the user: a person's name. */
  about: string | null;
  said_by: "user" | "inferred";
  happened_on: string | null;
  learned_at: string;
  /** The chat it was learned in, when that chat still exists. */
  chat: string | null;
  conversation_id: string | null;
  /** All of it in words: "you said, 20 Nov 2026, in “Trip to NYC”". */
  source: string;
  /** The user asked Enzo not to bring it up unasked (ADR 0094). */
  quiet: boolean;
  /** Why it comes with every message, whatever it is about (ADR 0121): an allergy, what they eat,
   * their language, how to answer. Null: only when a message is about it; absent: older gateways. */
  always?: "safety" | "diet" | "self" | "manner" | null;
}

export interface MemoryList {
  memories: Remembered[];
  /** Where the readable copy is, as the user types it: ~/Enzo/Memory.md. */
  file: string | null;
  /** Whether Enzo also finds things by meaning, in plain words (ADR 0030); absent from older gateways. */
  search?: string | null;
}

/** One line of a paste from another assistant, as the import card shows it (ADR 0064). */
export interface ImportRow {
  /** Its number on the card, from 1: what `saveImport` picks by. */
  n: number;
  text: string;
  kind: Remembered["kind"];
  /** secret: never saved; instruction: an order, never followed or saved; duplicate: Enzo
   * has it already, or an earlier line does; person: goes to People. */
  mark: "secret" | "duplicate" | "person" | "instruction" | null;
  /** The mark in words: "goes to People: Ana (sister)". */
  note: string | null;
  /** Ticked when the card opens. */
  checked: boolean;
  /** The date the other assistant gave ("2025-03-02"). */
  learned: string | null;
}

/** What an import saved, and why each skipped row was skipped. */
export interface Imported {
  memories: number;
  people: number;
  skipped: string[];
}

/** The daily brief now (ADR 0053): today's calendar, unread email, what is due, goals, birthdays. */
export interface BriefNow {
  /** "Fri 5 Dec: 3 events, 4 unread emails." */
  headline: string;
  /** The whole brief: plain text that reads as Markdown too. */
  text: string;
}

/** The user's control of the chat's browser (ADR 0111). `control` is a secret: memory only. */
export interface BrowserControl {
  control: string;
  site: string;
  /** Control ends after this many seconds with no input. */
  idle_s: number;
  /** Control ends after this many seconds in all. */
  max_s: number;
}

export interface BrowserControlState {
  active: boolean;
  site?: string | null;
  started_at?: string | null;
  idle_s: number;
  max_s: number;
}

/** What the user sends while in control: points are the frame's CSS pixels. */
export type BrowserInput =
  | { kind: "click"; x: number; y: number; count?: 1 | 2 }
  | { kind: "type"; text: string }
  | { kind: "key"; key: string }
  | { kind: "scroll"; x: number; y: number; dx: number; dy: number }
  | { kind: "back" };

/** A browser signed in to the web app (gap 13). Names come from a short fixed list, never
 * the raw user agent, and there is no address. */
export interface WebSession {
  id: string;
  browser: string;
  os: string;
  started_at: string;
  last_seen_at: string;
  this_browser: boolean;
}

/** A reminder, scheduled task or daily brief still to come (spec §9.3, ADR 0053). */
export interface Scheduled {
  id: number;
  kind: "reminder" | "task" | "brief";
  /** A reminder's words, or what a task does on each run. */
  text: string;
  next_at: string | null;
  /** The next time in the user's words: "Fri 21 Nov 09:00". */
  next: string | null;
  /** "every weekday at 09:00, until 1 Dec 2026". */
  schedule: string;
  timezone: string;
  /** Paused (ADR 0108): it keeps its schedule and runs nothing until resumed. Older gateways
   * leave it out: active. */
  status?: "active" | "paused";
  repeat: "once" | "hourly" | "daily" | "weekdays" | "weekly" | "monthly" | "yearly";
  ends_on: string | null;
  runs: number;
  /** A task: when it is done (its runs stay quiet until then). */
  stop_when: string | null;
  conversation_id: string | null;
  /** A task's own chat, where its runs happen. */
  chat_id: string | null;
  /** The goal it checks in on: closing the goal cancels it. */
  goal_id?: number | null;
}

/**
 * A watch (spec §9.4): Enzo checks something on its own with no model call and wakes up only
 * when it changes. It starts off; turning it on needs a check the user saw (`checkWatch`).
 */
export interface Watch {
  id: number;
  /** "the price of the blue kettle". */
  what: string;
  status: "off" | "on" | "stopped" | "done" | "cancelled";
  /** "the text at “.price” on shop.example/kettle, every 30 minutes". */
  checks: string;
  /** What counts as a change: "the number in it goes below 40". */
  change: string;
  /** "until Thu 10 Dec 2026, at most 1 wake". */
  ends: string;
  /** What Enzo does when it changes. */
  on_change: string;
  /** What it read last (outside content: show it as plain text), and when. */
  reads: string | null;
  read_at: string | null;
  next_check: string | null;
  /** Why a stopped one stopped: rate_limited, auth, failing. */
  stop_reason: string | null;
  last_error: string | null;
  wakes: number;
}

/** A watch read right now: what the user sees before turning it on. */
export interface WatchCheck {
  watch: Watch;
  reads: string;
  change: string;
  checked_at: string | null;
  /** Turning it on names this check: the one the user saw. */
  token: string;
}

/** What a change of a goal rests on (spec §6.5). */
export interface GoalEvidence {
  evidence: string | null;
  /** The user confirmed it, a check verified it, or its date passed. */
  basis: "user_confirmed" | "verified" | "timeline_ended" | null;
  /** Where the evidence can be found again. */
  source: string | null;
  happened_on: string | null;
  recorded_at: string;
  /** How it is known and when, in words: "you confirmed, 24 Nov 2026". */
  said: string;
}

export interface GoalStep {
  number: number;
  text: string;
  done: boolean;
  done_at: string | null;
  evidence: GoalEvidence | null;
}

/** A reminder or scheduled task that checks in on a goal. */
export interface GoalCheckIn {
  id: number;
  kind: "reminder" | "task";
  text: string;
  /** "every Monday at 09:00". */
  schedule: string;
  /** "Mon 30 Nov 09:00". */
  next: string | null;
}

/** Something the user is working toward (spec §6.4). */
export interface Goal {
  id: number;
  title: string;
  status: "open" | "done" | "dropped";
  due_on: string | null;
  /** "Tue 15 Dec 2026". */
  due: string | null;
  /** Where its work lives, as the user types it: ~/Enzo/passport. */
  folder: string | null;
  created_at: string;
  closed_at: string | null;
  /** The chat it was set in, when that chat still exists. */
  chat: string | null;
  conversation_id: string | null;
  steps: GoalStep[];
  check_ins: GoalCheckIn[];
  /** Why it was closed, when it is. */
  closing: GoalEvidence | null;
  /** The documents in its folder, newest first (absent from older gateways). */
  documents?: DeliveredFile[];
}

export interface GoalList {
  goals: Goal[];
  /** Where the read-only copy is, as the user types it: ~/Enzo/Goals.md. */
  file: string | null;
}

/** The daily spending limit for models; null: no limit. */
export interface DailyLimit {
  daily_usd: number | null;
  /** Today's, with what the user allowed on a card. */
  today_usd: number | null;
  spent_usd: number;
}

/** A way to make images or videos with one of the user's accounts (ADR 0045). */
export interface MediaMaker {
  name: string;
  kind: "image" | "video";
  provider: string;
  /** The provider in words: "OpenAI", "xAI". */
  account: string;
  model: string;
  recommended: boolean;
  /** False: the provider has no such API now (`note` says why). */
  available: boolean;
  connected: boolean;
  note: string | null;
  /** The published price in words, or null when unknown. */
  price: string | null;
}

/** An image or video Enzo asked a provider for, with what it cost. */
export interface MediaMade {
  kind: string;
  account: string;
  model: string;
  prompt: string;
  started_at: string;
  outcome: "made" | "blocked" | "failed";
  cost_usd: number | null;
  estimated_usd: number | null;
  path: string | null;
  error: string | null;
}

/** Today's spending on images and videos, the daily limit, and what was made. */
export interface MediaOverview {
  spent_today_usd: number;
  /** null: no limit. */
  limit_usd: number | null;
  /** The user set it (else it is Enzo's default). */
  limit_chosen: boolean;
  made_today: number;
  unknown_costs_today: number;
  makers: MediaMaker[];
  recent: MediaMade[];
}

/** One thing Enzo knows about someone, with where it came from (spec §6.5). */
export interface PersonFact {
  id: number;
  kind: "relation" | "birthday" | "likes" | "food" | "contact" | "other" | "tie";
  /** "Likes: dark chocolate", "Sister of: Sam". */
  line: string;
  text: string;
  said_by: "user" | "inferred";
  happened_on: string | null;
  learned_at: string;
  chat: string | null;
  conversation_id: string | null;
  /** "you said, 20 Nov 2026, in “Gift ideas”". */
  source: string;
}

/** A goal, reminder or task about someone. */
export interface PersonLink {
  kind: "goal" | "reminder" | "task";
  id: number;
  text: string;
  /** A goal's status, or a reminder's schedule in words. */
  status: string;
  next: string | null;
}

/** Something the user lent, borrowed, owes, is owed or waits for (spec §6.4). */
export interface TrackedItem {
  id: number;
  title: string;
  kind: "lent" | "borrowed" | "owed_to_me" | "i_owe" | "waiting_for" | "other";
  /** "lent to Sam". */
  what: string;
  status: "open" | "done" | "dropped";
  due_on: string | null;
  /** "Sat 5 Dec 2026". */
  due: string | null;
  remains: string | null;
  folder: string | null;
  person_id: number | null;
  person: string | null;
  created_at: string;
  closed_at: string | null;
  chat: string | null;
  /** Why it was closed: "you confirmed, 28 Nov 2026: Sam returned it". */
  closing: string | null;
}

/** Someone in the user's life (spec §6.4, ADR 0036). */
export interface Person {
  id: number;
  name: string;
  aliases: string[];
  relation: string | null;
  /** "14 March". */
  birthday: string | null;
  facts: PersonFact[];
  /** Ties either way: "Priya is Sam's sister". */
  ties: string[];
  links: PersonLink[];
  tracked: TrackedItem[];
  created_at: string;
  chat: string | null;
  added_by_hand: boolean;
}

export interface PeopleList {
  people: Person[];
  /** Where the readable copy is, as the user types it: ~/Enzo/People.md. */
  file: string | null;
}

/** How a task run or a watch's wake went: a report, nothing new yet, done, waiting for
 * approval, failed, or (a watch) stopped. */
export type RunOutcome =
  | "delivered"
  | "reported"
  | "quiet"
  | "finished"
  | "needs_approval"
  | "failed"
  | "stopped";

/** A reminder, a task's report or a watch's, that arrived in a chat: shown after `after`
 * messages. */
export interface ScheduledNotice {
  kind: "reminder" | "task" | "brief" | "watch";
  /** A task: what it does. A watch: what it watches. */
  task: string | null;
  /** A reminder's words, or the run's report (a watch's is the whole line to show; a brief's is
   * the whole brief, plain text that reads as Markdown too). */
  text: string;
  due_at: string;
  delivered_at: string;
  /** It arrived well after its time: Enzo was not running then. */
  late: boolean;
  after: number;
  outcome: RunOutcome;
  /** When it was due, in the user's zone: "Fri 09:00". */
  due: string;
  /** A task's own chat, where the whole run can be read. */
  chat_id: string | null;
}

/** How a helper is doing: at work, waiting for the user's approval, or how it ended. */
export type HelperStatus = "working" | "waiting" | "done" | "failed" | "stopped" | "interrupted";

/** A helper: long work Enzo handed to a child agent in its own chat (spec §9.5). */
export interface Helper {
  id: number;
  /** A short name: "Compare 5 laptops". */
  title: string;
  status: HelperStatus;
  /** 1: the user's chat handed it the work; 2: another helper did. */
  depth: number;
  /** Its own chat: open it to watch it, answer its approval, or stop it (Esc). */
  chat_id: string | null;
  /** The chat that handed it the work, and the user's own chat at the top. */
  parent_id: string | null;
  conversation_id: string | null;
  coordinator_id: number | null;
  created_at: string;
  finished_at: string | null;
  /** Steps it took, and what its model calls used (the user's own accounts pay). */
  steps: number;
  calls: number;
  cost_usd: number | null;
  plan: boolean;
  /** On the plan: what its calls would cost on an API key (#92); null: no published price. */
  plan_estimate_usd?: number | null;
  /** Tokens (in + out) it used so far, and the limit it stops at (#92); null: no limit. */
  tokens?: number;
  token_limit?: number | null;
  /** While it waits: the action it asks the user to approve, in plain words. */
  waiting: string | null;
}

/** A line about a helper in a chat's timeline: "Helper #3 “Compare 5 laptops” finished." */
export interface HelperNotice {
  helper: number;
  kind: "started" | "waiting" | "done" | "failed" | "stopped" | "interrupted" | "resumed";
  text: string;
  after: number;
  at: string;
  chat_id: string | null;
}

/** A workflow (spec §9.6): a repeatable plan in code, each step a helper with its own tools. */
export interface Workflow {
  /** Its name in code, as `/run` takes it: "compare-products". */
  name: string;
  title: string;
  about: string;
  version: number;
  /** A hash of the whole definition: the same plan has the same fingerprint. */
  fingerprint: string;
  inputs: {
    name: string;
    about: string;
    /** A list: one step runs once per item. */
    many: boolean;
    required: boolean;
    default: string | null;
  }[];
  steps: WorkflowPlanStep[];
  /** Why it cannot start now ("connect Gmail first: /login google read"); null: it can. */
  needs: string | null;
  /** How to start it in the terminal: "/run compare-products <pages> ; [wants]". */
  usage: string;
}

export interface WorkflowPlanStep {
  name: string;
  title: string;
  /** The list input it runs once per item of, if any. */
  each: string | null;
}

export type WorkflowRunStatus =
  | "running"
  | "waiting"
  | "done"
  | "failed"
  | "stopped"
  | "interrupted";

/** One run of a workflow: the plan it followed (version, fingerprint), how it went. */
export interface WorkflowRun {
  id: number;
  workflow: string;
  title: string;
  version: number;
  fingerprint: string;
  status: WorkflowRunStatus;
  inputs: Record<string, string | string[]>;
  /** The chat it reports to. */
  conversation_id: string | null;
  started_by: "user" | "enzo" | "schedule";
  created_at: string;
  finished_at: string | null;
  steps: number;
  steps_done: number;
  calls: number;
  cost_usd: number | null;
  plan: boolean;
  /** Why it did not finish, in plain words. */
  error: string | null;
  result: string | null;
}

/** One step of a run: its input, its output, and the agent that did it. */
export interface WorkflowStep {
  id: number;
  index: number;
  item_index: number;
  step: string;
  title: string;
  item: string | null;
  status:
    | "pending"
    | "working"
    | "waiting"
    | "done"
    | "failed"
    | "stopped"
    | "interrupted"
    | "skipped";
  input: string | null;
  output: string | null;
  /** Its helper and its own chat (open it to watch, answer an approval, or stop it). */
  helper: number | null;
  chat_id: string | null;
  brains: string[];
  models: string[];
  calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  plan: boolean;
  started_at: string | null;
  finished_at: string | null;
  ms: number | null;
  /** While it waits: the action it asks the user to approve. */
  waiting: string | null;
}

export interface WorkflowRunDetail extends WorkflowRun {
  plan_steps: WorkflowPlanStep[];
  step_runs: WorkflowStep[];
}

/** A line about a workflow run in a chat's timeline; a finished run's carries its result. */
export interface WorkflowNotice {
  run: number;
  kind: "started" | "waiting" | "resumed" | "done" | "failed" | "stopped" | "interrupted";
  text: string;
  result: string | null;
  after: number;
  at: string;
}

/** Something that happened while no turn of this app was running. */
export type GatewayEvent =
  | {
      /** What waits or runs in this chat changed, here or in another window (ADR 0117). */
      kind: "chat";
      conversation_id: string;
    }
  | {
      /** A panel was filled or could not be (ADR 0101): redraw Home. */
      kind: "panel";
      panel: number;
      state: "preview" | "on" | "failed";
    }
  | {
      kind: "reminder";
      reminder: number;
      text: string;
      /** What to show: the text, with a note when it is late. */
      words: string;
      late: boolean;
      conversation_id: string | null;
      /** When a repeating reminder comes next, or null when it is done. */
      next: string | null;
    }
  | {
      kind: "task";
      task: number;
      outcome: RunOutcome;
      /** "Check the weather: Sunny, 21°C." */
      words: string;
      chat_id: string | null;
      conversation_id: string | null;
      /** The task ended with this run. */
      stopped: boolean;
    }
  | {
      kind: "helper";
      /** Null for "reported": the chat that asked replied about its helpers' reports. */
      helper: number | null;
      status: HelperStatus | "reported" | "started" | "resumed";
      /** The line to show, or null when there is nothing to say (a step, a reply). */
      words: string | null;
      /** The helper's own chat, and the user's chat its lines show in. */
      chat_id?: string | null;
      conversation_id: string | null;
    }
  | {
      kind: "brief";
      brief: number;
      run: number;
      outcome: RunOutcome;
      /** The first line, with a note when it is late: what a notification says. */
      words: string;
      /** The whole brief. */
      text: string;
      late: boolean;
      /** When it was due, in the user's zone: "Fri 07:30". */
      due: string;
      /** The chat it was set in, where it arrives. */
      conversation_id: string | null;
    }
  | {
      kind: "watch";
      watch: number;
      outcome: RunOutcome;
      /** The whole line to show: "the kettle's price: now $39.00, under your $40." */
      words: string;
      chat_id: string | null;
      conversation_id: string | null;
      /** The watch is no longer on (its last wake, or it stopped). */
      stopped: boolean;
    }
  | {
      kind: "workflow";
      run: number;
      workflow: string;
      title: string;
      status: WorkflowNotice["kind"];
      /** The line to show. */
      words: string;
      /** A finished run's result. */
      result: string | null;
      /** The chat the run reports to. */
      conversation_id: string | null;
    };

export interface ApprovalCard {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string | null;
  detail: string | null;
  /** Private details the action includes, one plain line each (ADR 0029). */
  privacy?: string[];
  /** What "Approve for this session" also covers; null: it asks every time (ADR 0049). */
  session?: string | null;
  /** When `session` is null: why it always asks ("deletes"). */
  always_asks?: string | null;
  /** A one-time sign-in card (reference-app gap 2): the app asks for a username and password and sends
   * them with `signInOnce`, never into the chat. Absent or null on every other card. */
  login?: { site: string | null; username_hint: string | null } | null;
}

/** One of the playbooks Enzo follows (ADR 0050): the user's own file, or a built-in default. */
export interface Playbook {
  name: string;
  /** Null when the user's file does not load (see `problem`). */
  title: string | null;
  when: string | null;
  source: "yours" | "built-in";
  /** The user's file replaces the built-in playbook of the same name. */
  replaces_builtin: boolean;
  /** Where the user's file is, as they would type it; null for a built-in. */
  location: string | null;
  /** Why the user's file is not followed; null when it is. */
  problem: string | null;
}

/** A playbook's whole file, as shown to the user. */
export interface PlaybookText extends Playbook {
  text: string;
  /** The user's file as shown (a hash; null: none yet): send it back with an edit. */
  seen: string | null;
}

export interface PlaybookList {
  /** The user's playbooks folder, as they would type it. */
  folder: string;
  playbooks: Playbook[];
}

/** About you (ADR 0061): the user's standing instructions, sent with every message. */
export interface AboutYou {
  text: string;
  /** The file as shown (a hash; null: none yet): send it back with an edit. */
  seen: string | null;
  /** Why it is not used (it holds a secret, it is too long); null when it is. */
  problem: string | null;
  /** Where the file is, as the user would type it. */
  location: string;
  /** The most characters it may hold. */
  limit: number;
}

/** A character Enzo can have (ADR 0081): one line for the picker. */
export interface PersonaPreset {
  id: "friend" | "aide" | "playful" | "plain" | "own" | (string & {});
  label: string;
  blurb: string;
}

/** Enzo's persona (ADR 0081): the name the user gave it and its character. */
export interface Persona {
  /** "Enzo" unless the user renamed it. */
  name: string;
  preset: string;
  /** Why a part of the choice is not used (a bad hand edit, own words missing); null when all is. */
  problem: string | null;
  presets: PersonaPreset[];
  /** The user's own words (`persona.md`), kept like About you. */
  words: AboutYou;
  /** The longest name. */
  name_limit: number;
}

/** A change to the persona: what is left out stays, so a rename never picks the character
 * again and a pick never renames. An empty name is Enzo. */
export interface PersonaEdit {
  name?: string;
  preset?: string;
}

/** An MCP server the user adds (ADR 0062): a URL, or a command with its arguments. */
export interface ConnectorSpec {
  /** 2-31 lowercase letters, digits or dashes: it names the server's tools and toolbox. */
  name: string;
  url?: string;
  command?: string;
  args?: string[];
  /** A URL's header for the key (default `Authorization: Bearer <key>`). */
  header?: string;
  /** A command's environment variable for the key. */
  env?: string;
  /** A URL: sign in to the server (OAuth) instead of pasting a key (ADR 0098). */
  sign_in?: boolean;
  /** Only when adding a signed-in server: the finished sign-in attempt that gave its tokens. */
  login_id?: string;
}

/** A sign-in to an MCP server (ADR 0098): open `url` in the browser, then poll by `login_id`. */
export interface ConnectorSignInStart {
  login_id: string;
  /** A local address on the gateway that forwards to the server's sign-in page. */
  url: string;
}

export interface ConnectorSignInStatus {
  status: "pending" | "connected" | "failed";
  message: string | null;
  /** Once connected (a new server): its tools, for the user to confirm the reads. */
  preview: ConnectorPreview | null;
  /** The connector, when it was added at once: a service Enzo offers (ADR 0120). */
  added?: Connector | null;
}

/** One of a server's tools, as the user is shown it. */
export interface ConnectorTool {
  name: string;
  title: string;
  /** It changes something, so it asks first; otherwise it only reads. */
  changes: boolean;
  /** Offered to Enzo; false once the user turned it off (absent from older gateways: on). */
  on?: boolean;
}

/** What a server offers, before it is saved. */
export interface ConnectorPreview {
  name: string;
  label: string;
  tools: ConnectorTool[];
  /** What Enzo keeps to at this service, e.g. that it can only read there (ADR 0115). */
  note?: string | null;
}

/** A server the user added, and how it is doing. */
export interface Connector {
  name: string;
  label: string;
  transport: "http" | "stdio";
  /** The URL or the command line (never a key). */
  where: string;
  has_key: boolean;
  /** Signed in to rather than given a key (ADR 0098). */
  sign_in: boolean;
  state: "working" | "stopped" | "failed" | "checking";
  /** Why it is stopped or failed. */
  detail: string | null;
  tools: ConnectorTool[];
}

/** A kind of action the user approved for this session in one chat (ADR 0049). */
export interface SessionApproval {
  id: string;
  /** The kind, in plain words: "pytest in ~/code/calc". */
  words: string;
  since: string;
}

/** A code project folder the user lets Enzo work in (ADR 0041). */
export interface Project {
  id: number;
  /** The folder's own name: "app". */
  name: string;
  /** As the user would type it: "~/code/app". */
  folder: string;
  /** The full real path. */
  path: string;
  /** The project's notes file Enzo follows there ("AGENTS.md"), if it has one (EZ-11). */
  notes?: string | null;
}

/** A discretion rule the user stated (spec §12.5): what Enzo never shares with others. */
export interface PrivacyRule {
  id: number;
  /** The rule in plain words: "Don't mention my health to anyone". */
  text: string;
  kinds: string[];
  words: string[];
  /** All it covers, in words: "health, and the words “work”". */
  covers: string;
  /** "all": every chat; "chat": only the chat it was set in. */
  scope: "all" | "chat";
  conversation_id: string | null;
  /** That chat's title, when it has one. */
  chat: string | null;
  /** The user's own words that stated it. */
  quote: string;
  created_at: string;
}

export interface StoredMessage {
  role: "system" | "user" | "assistant" | "tool";
  parts: StoredPart[];
  /**
   * Who wrote it, when not the user: "schedule" (a scheduled task's run), "watch" (a watch
   * saw a change), "brief" (the work a helper was given, in its own chat), "handoff"
   * (helpers' reports, for Enzo to review), "signin" (the user's own message, run again after
   * the sign-in it waited for).
   */
  origin?: "schedule" | "watch" | "brief" | "handoff" | "signin";
  /** Sent while Enzo worked: it joined that job, and started none (ADR 0117). */
  joined?: boolean;
  /** Older messages were summarized just before this one (how many turns the summary covers). */
  summarized?: number;
  /** Files the turn made, on its reply (ADR 0038). */
  files?: DeliveredFile[];
  /** Cards the turn showed, on its reply (ADR 0042). */
  cards?: Card[];
  /** Prices the reply gave that nothing Enzo read holds, on its reply (ADR 0079). */
  unchecked?: string[];
  /** Where results Enzo never keeps came from, on its reply (ADR 0080). */
  sources?: Source[];
  /** The memories and past chats its prompt held, on its reply (ADR 0084). */
  used?: Used;
}

/** One thing Enzo did on its own, in the chat it arrived in (spec §10.1). */
export interface FeedItem {
  kind: "reminder" | "task" | "brief" | "watch" | "helper" | "workflow";
  /** A reminder: delivered. A task run: reported, finished, needs_approval or failed. A watch:
   * reported, needs_approval, failed or stopped. A helper or a run: waiting, done, failed,
   * stopped or interrupted. */
  outcome: string;
  /** A task: what it does. A watch: what it watches. */
  task: string | null;
  /** A reminder's words or a report; a helper's or a run's line, worded whole. */
  text: string;
  /** It arrived well after its time: Enzo was not running then. */
  late: boolean;
  /** When a reminder, task or watch was due, in the user's zone: "Fri 09:00". */
  due: string | null;
  /** When it arrived. */
  at: string;
  /** The chat it arrived in: opening the item opens it. */
  conversation_id: string;
  chat_title: string | null;
  /** A task's, watch's or helper's own chat, where the whole run can be read. */
  chat_id: string | null;
  /** It asked for the user's approval when it arrived (history: it stays true). */
  needs_you: boolean;
  /**
   * Its card is still open now, in `chat_id ?? conversation_id`. Missing from gateways
   * before 0.3.0: look the chat up there instead.
   */
  card_open?: boolean;
  /** It arrived after the user last looked at the feed. */
  new: boolean;
}

export interface Feed {
  /** Newest first. */
  items: FeedItem[];
  /** How many of these are new. */
  unread: number;
  seen_at: string | null;
}

/** One block of a panel: data the apps draw, never code (ADR 0101 #4). Every string is plain
 * text; only `**bold**` is markup. */
export type PanelBlock =
  | { type: "summary"; text: string }
  | {
      type: "stat";
      value: string;
      label: string;
      /** An arrow only: no red or green. */
      change: { direction: "up" | "down"; text: string } | null;
    }
  | { type: "list"; rows: PanelRow[] }
  | { type: "table"; columns: string[]; rows: string[][] }
  | { type: "bars"; values: number[]; first_label: string; last_label: string }
  | { type: "progress"; label: string; value: number; max: number }
  | { type: "tiles"; tiles: { value: string; label: string }[] }
  /** Bars from the middle, right for up and left for down, drawn against the largest value. */
  | { type: "moves"; label: string; rows: { label: string; value: number; text: string }[] };

/** A list row. `spark` (2 to 24 numbers) draws a small line before the value; `change` an
 * arrow and words under it. Both are left out when the row has none. */
export interface PanelRow {
  title: string;
  detail: string;
  value: string;
  spark?: number[] | null;
  change?: { direction: "up" | "down"; text: string } | null;
}

/** A panel on Home: Enzo's own (goals, ideas, saved) or one the user asked for (ADR 0101). */
export interface Panel {
  /** "weather", "goals", "ideas", "saved" or "automations"; a panel the user asked for has its
   * number. */
  key: string;
  builtin: boolean;
  title: string;
  /** A short word to draw as a 16px icon. */
  icon: string;
  blocks: PanelBlock[];
  /** When it was last filled. */
  refreshed_at: string | null;
  /** preview: shown in a chat, waiting for its yes. on: refreshes on its schedule. failed: the
   * last refresh did not work (the blocks are the last good ones; `reason` says why). */
  state: "preview" | "on" | "failed";
  reason: string | null;
  /** hourly, daily, weekdays or weekly. */
  every: string | null;
  /** A panel the user asked for: its own chat, where its prompt and runs are. */
  chat_id: string | null;
  /** A run is filling it now. */
  refreshing: boolean;
  hidden: boolean;
  /** The user made it span the whole row of Home's grid (`saveHomeLayout`). */
  wide?: boolean;
  /** The Automations panel: one entry per thing that runs on its own, with what cancels it
   * (`task`/`reminder`: `cancelScheduled`, `watch`: `cancelWatch`, `panel`: `deletePanel`);
   * null for the other panels (ADR 0102 #5). */
  items?: Automation[] | null;
  /** What the panel needs from the user first: "location" (the weather panel, until the user
   * shares where they are with `shareLocation`) or "google" (the calendar and inbox panels,
   * until Google is connected in Settings → Accounts). */
  asks?: "location" | "google" | null;
  /** The inbox panel: how many unread, "20+" when there may be more. */
  count?: string | null;
}

/** One thing that runs on its own (ADR 0102 #5). */
export interface Automation {
  kind: "task" | "reminder" | "watch" | "panel";
  id: number;
  text: string;
  /** When it runs next, in the user's words; null when it has none. */
  next: string | null;
}

/** A service Enzo needed and could not use because it is not connected (ADR 0102 #2). */
export interface HomeConnect {
  service: "google" | "github" | "model";
  /** "Google": draw it strong. */
  label: string;
  /** What Enzo would have done, in the user's words: "read your email". */
  reason: string;
  /** The whole sentence: "Connect Google so Enzo can read your email." */
  text: string;
  /** Where Connect goes in Settings: "connections" or "accounts". */
  settings_section: string;
}

/** The next thing to connect (ADR 0101 #2.1), and the connection cards (ADR 0102 #2).
 * `step` and `text` are null when only `connect` has cards. */
export interface HomeSetup {
  step: "model" | "google" | null;
  text: string | null;
  connect: HomeConnect[];
}

/** A repeated ask's rhythm (ADR 0102 #1): the weekday, or the time of day (24-hour "09:00"). */
export interface HomeRoutine {
  weekday: string | null;
  time: string | null;
}

/** Enzo's open idea on Home. A repeated ask the coach noticed is `kind: "pattern"`. */
export interface HomeSuggestion extends Idea {
  kind: "idea" | "pattern";
  /** pattern: what the user keeps asking, in their words. */
  ask: string | null;
  routine: HomeRoutine | null;
  /** pattern: "You ask for **the sales numbers** on **Mondays**", in parts. */
  parts: { text: string; strong: boolean }[];
  /** pattern with a routine: "Every Monday at 09:00: <ask>", typed into a chat for the user. */
  schedule_text: string | null;
}

/** An email from the last week that usually carries a date to act on (ADR 0102 #3). */
export interface HomeDeadline {
  /** Names the card for `dismissHappened`. */
  key: string;
  kind: "bill" | "renewal" | "travel" | "invite" | "delivery";
  /** Outside words, cleaned: draw as text. */
  sender: string;
  subject: string;
  at: string | null;
  gmail_url: string;
}

/** What opening a card opens: a chat (at its approval), a watch, or a web address. */
export interface HomeOpens {
  kind: "chat" | "watch" | "url";
  conversation_id: string | null;
  approval_id: string | null;
  watch_id: number | null;
  url: string | null;
}

/** Something that needs the user: an open approval, reply drafts to review, a watch waiting
 * for its yes. */
export interface HomeNeed {
  kind: "approval" | "drafts" | "watch" | "panel" | "deadline";
  text: string;
  at: string | null;
  opens: HomeOpens;
  /** A deadline card (it opens in Gmail). */
  deadline?: HomeDeadline | null;
}

/** A feed item on Home, or work still going (`running`). */
export interface HomeHappened extends FeedItem {
  /** Names the card for `dismissHappened`. */
  key: string;
  running: boolean;
}

/** Everything Home draws, in one response (ADR 0101 #3): an empty band is `[]` or null. */
export interface Home {
  setup: HomeSetup | null;
  needs_you: HomeNeed[];
  today: BriefNow | null;
  /** Work still going first, then what arrived since the user last looked. */
  happened: HomeHappened[];
  /** Enzo's open ideas; repeated asks are pattern cards. */
  suggestions: HomeSuggestion[];
  /** Built-in panels first, then the user's in their order. */
  panels: Panel[];
}

/** Whether voice notes work here, with whose account and at what price (ADR 0052). */
export interface VoiceStatus {
  available: boolean;
  /** Why not, in words; null when available. */
  reason: string | null;
  /** "OpenAI". */
  account: string | null;
  model: string | null;
  /** The published price per minute of audio; null: unknown. */
  per_minute_usd: number | null;
}

/** What a voice note said, for the user to read before sending. */
export interface VoiceTranscript {
  text: string;
  seconds: number | null;
  /** null: unknown (never 0). */
  cost_usd: number | null;
  model: string;
}

/** What the Library holds (spec §10.2, ADR 0042). */
export type LibraryKind = "document" | "sheet" | "deck" | "web_page" | "other";

/** A document, sheet, deck or web page the user keeps, in their Enzo folder. */
export interface LibraryItem {
  id: number;
  /** Inside the Enzo folder: what `GatewayClient.file` takes to save it. */
  path: string;
  title: string;
  kind: LibraryKind;
  /** "delivered": Enzo made it in a chat. "marked": the user kept it. */
  origin: "delivered" | "marked";
  conversation_id: string | null;
  /** The chat it was made in, when that chat still exists. */
  chat: string | null;
  created_at: string;
  updated_at: string;
  location: string;
  bytes: number;
  media_type: string;
}

export interface LibraryList {
  items: LibraryItem[];
  /** The Enzo folder, as the user types it: ~/Enzo. */
  folder: string;
  /** A search found items by meaning as well as by words; false: by words only (search by
   * meaning is off on this computer, or still getting ready). ADR 0047. */
  by_meaning: boolean;
}

/** An item's text as it is now, to read it in an app. */
export interface LibraryText {
  item: LibraryItem;
  text: string;
  /** Longer than an app is sent; the file has all of it. */
  truncated: boolean;
  pages: number | null;
}

/** One part of a stored message: text, an image, a tool call (with its step) or a result. */
export interface StoredPart {
  type: string;
  text?: string;
  /** An image (`type: "image"`): its size; a tool result's images are in `images`. */
  width?: number;
  height?: number;
  images?: StoredPart[];
  name?: string;
  content?: string;
  /** A tool call's id; a result names the call it answers with `call_id`. */
  id?: string;
  call_id?: string;
  /** A tool call's step in plain words, e.g. "Reading plan.md" (#40). */
  label?: string;
  /** How long a tool call took (#49). */
  latency_ms?: number;
  is_error?: boolean;
}

/** What a chat used, in total and for each of the user's messages, in order (#49). */
export interface ConversationUsage {
  total: Usage;
  turns: Usage[];
}

/** What some brain calls cost (`GET /usage`, spec §13). An unpriced call is counted apart,
 * never as $0. */
export interface Spend {
  /** Paid per token on the user's own keys, at published prices. */
  cost_usd: number;
  /** Calls on a key with no published price: cost unknown. */
  unpriced: number;
  /** Calls paid by the user's ChatGPT plan. */
  plan_calls: number;
  /** What those would have cost on an API key, where a price is known (#92). */
  plan_estimate_usd: number;
  /** Plan calls that answered with no estimate: left out of `plan_estimate_usd`. */
  plan_unestimated: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_input_tokens: number;
}

/** Phone pings (ADR 0083): the phone hears that Enzo has something, never what. */
export interface PhonePings {
  on: boolean;
  /** "https://ntfy.sh", or the user's own ntfy server. */
  server: string;
  /** The secret topic to subscribe to in the ntfy app; null while off. */
  topic: string | null;
  /** The subscribe link (server and topic); null while off. */
  subscribe: string | null;
}

/** How a saved login signs in (gap 11): only "password" keeps a password; the others use
 * the site's own button for that account. */
export type LoginMethod = "password" | "google" | "microsoft" | "email_code";

/** One saved login (ADR 0093): where it signs in and as whom. There is no password here, ever. */
export interface SavedLogin {
  id: string;
  /** The site's origin: scheme, host and port, e.g. "https://example.com". */
  site: string;
  username: string;
  /** Absent from older gateways, where every login is a password one. */
  method?: LoginMethod;
}

/** The login vault (ADR 0093): whether it exists, whether it is unlocked, and what it holds. */
export interface LoginVault {
  set_up: boolean;
  unlocked: boolean;
  logins: SavedLogin[];
}

/** Draft replies ahead (ADR 0082): reply drafts saved in Gmail after the brief, never sent. */
export interface DraftReplies {
  on: boolean;
  /** What to know now, in plain words: it needs a daily brief, or Gmail, first. */
  words: string;
}

/** Keep sensitive topics out of memory (ADR 0089): the user's switch, off until they turn it on. */
export interface SensitiveTopics {
  on: boolean;
  /** What it means now, in plain words. */
  words: string;
}

/** What Enzo spent on models across every chat, in the user's time zone. */
/** Quiet hours (ADR 0071) and nudge controls (ADR 0095): when reports Enzo makes on its own make no notification. */
export interface QuietHours {
  /** "22:00" and "07:30" on the user's clock; null when there are none. */
  start: string | null;
  end: string | null;
  /** Quiet days of the week ("mon" … "sun"), in week order. */
  days: string[];
  /** Kinds of report that never notify, at any hour ("brief", "watch", "email", "helper", "workflow", "task"). */
  feed_only: string[];
  /** Reports that waited during this quiet: told in one note when it ends. */
  held: number;
}

export interface Spending {
  zone: string;
  days: number;
  today: Spend;
  /** Today and the six days before it. */
  week: Spend;
  total: Spend;
  /** In chats Enzo started on its own (scheduled tasks, watches, helpers). */
  by_enzo: Spend;
  /** Newest first; days with calls only. `day` is YYYY-MM-DD. */
  per_day: { day: string; spend: Spend }[];
  /** Most spent first. */
  per_model: { model: string; provider: string; spend: Spend }[];
  /** The chats that cost the most; `deleted`: gone or in the trash (never shown by name);
   * `temporary`: a temporary chat (ADR 0065, never shown by name). The deleted chats are one
   * row and the temporary ones another, `chats` saying how many it holds (`id` null). */
  top_chats: {
    id: string | null;
    title: string | null;
    by_enzo: boolean;
    deleted: boolean;
    temporary: boolean;
    chats: number;
    spend: Spend;
  }[];
}

/** The guided first run (ADR 0048): finished once, later starts open the chat. */
export interface SetupStatus {
  done: boolean;
  finished_at: string | null;
  /** The step for macOS permissions applies (a Mac with desktop control on). */
  mac: boolean;
}

/** A newer Enzo release, and whether the apps can install it here (ADR 0054). */
export interface UpdateStatus {
  current: string;
  /** The newest release; null when not known (offline, or checks turned off). */
  latest: string | null;
  available: boolean;
  /** One click installs it here. */
  can_update: boolean;
  /** When it can't: what the user does instead. */
  how: string | null;
  /** What's new: the release's page. */
  notes: string;
}

export interface Updated {
  version: string;
  /** The gateway restarts on the new code right after answering. */
  restarting: boolean;
}

/** macOS Screen Recording and Accessibility for Enzo, as `enzo doctor` checks them. */
export interface DesktopPermissions {
  ok: boolean;
  /** Each permission: allowed, or off with where to turn it on. */
  checks: { ok: boolean; line: string }[];
}

/** A provider account the user can connect. Never carries the secret. */
export interface ProviderConnection {
  provider: string;
  connected: boolean;
  method: string | null;
  connected_at: string | null;
  methods: string[];
  models: string[];
  /** Service accounts (e.g. web search) unlock tools instead of models. */
  tools: string[];
  purpose: string | null;
  /** Tells accounts apart, e.g. the email of the ChatGPT account that is signed in. */
  label: string | null;
  /** Why a saved account cannot be used now, and how to fix it (issue #233). */
  problem?: string | null;
  /**
   * Google only: whose sign-in app is used: Enzo's ("enzo": one click), the user's own ("yours")
   * or one from the environment ("configured"). Null: none yet, the user sets one up (ADR 0112).
   */
  sign_in_app?: "enzo" | "yours" | "configured" | null;
  /** GitHub, through Enzo's own app: where the user chooses the repositories Enzo may use. */
  repositories_url?: string | null;
  /** GitHub: signing in opens GitHub's page and comes back to Enzo, with no code to type. */
  one_click?: boolean;
}

/** A Sign in with ChatGPT attempt: open `url` in the browser, then poll by `login_id`. */
export interface ChatGPTSignInStart {
  login_id: string;
  /** A local address on the gateway that forwards to OpenAI's sign-in page. */
  url: string;
}

export interface ChatGPTSignInStatus {
  status: "pending" | "connected" | "failed";
  message: string | null;
  /** The first sign-in on this computer: say once that replies now use the plan. */
  first_time: boolean;
  /** Where the user reviews and limits what Enzo uses of their ChatGPT plan. */
  usage_url: string;
}

/** What a Google sign-in asks for: everything Enzo offers, or reading only. */
export type GoogleAccess = "full" | "read";

/** A Sign in with Google attempt, or (no OAuth client yet) a request for the user's own. */
export interface GoogleSignInStart {
  login_id: string | null;
  /** A local address on the gateway that forwards to Google's consent page. */
  url: string | null;
  needs_client: boolean;
  message: string | null;
}

export interface GoogleSignInStatus {
  status: "pending" | "connected" | "failed";
  message: string | null;
}

/** A Sign in with Tavily attempt. */
export interface TavilySignInStart {
  login_id: string;
  /** A local address on the gateway that forwards to Tavily's page. */
  url: string;
}

export interface TavilySignInStatus {
  status: "pending" | "connected" | "failed";
  message: string | null;
}

/**
 * A GitHub sign-in attempt: open `url` in the browser. Without one, GitHub can't come back to this
 * Enzo: show `user_code` and `verification_url` instead. Then poll by `login_id`.
 */
export interface GitHubSignInStart {
  login_id: string;
  /** One click: a local address on the gateway that forwards to GitHub's page. */
  url?: string | null;
  verification_url: string;
  user_code: string;
  interval: number;
  expires_in: number;
}

export interface GitHubSignInStatus {
  /** Still "pending" with an `install_url`: signed in, and choosing repositories in the browser. */
  status: "pending" | "connected" | "failed";
  message: string | null;
  /** Signed in, but no repository chosen yet: GitHub's page where the user picks them. */
  install_url?: string | null;
}

/** What disconnecting did, as facts: each app words it for its own screen. */
export interface Disconnected {
  /** How the account was connected ("api_key", "chatgpt", "google", "github", "tavily"); null: it was not. */
  method: string | null;
  /** The signed-in account, e.g. its email. */
  label: string | null;
  /**
   * For a sign-in (null for a key): "confirmed" (the provider ended the session),
   * "already_ended" (the provider said it no longer worked), or "not_confirmed" (no yes from the
   * provider: Enzo forgot the tokens anyway, and the user can end it in the provider's settings).
   */
  remote_sign_out: "confirmed" | "already_ended" | "not_confirmed" | null;
  /** Why it was not confirmed; null when Enzo had no way to ask. */
  remote_failure: "unavailable" | "refused" | null;
}

export interface Connected {
  /** The sign-in this key replaced (ChatGPT, for the OpenAI account), ended first. */
  replaced: Disconnected | null;
}

export interface ConnectionCheck {
  ok: boolean;
  detail: string | null;
}

export interface TurnContext {
  timezone?: string;
  device?: string;
  /** Images kept with `uploadImage` first, in the order the user attached them. */
  images?: string[];
  /** The message's own id (a UUID the app makes): sent twice with it, it still runs once. */
  id?: string;
  /** Wait for the end of what Enzo does now, instead of joining it (ADR 0117). */
  later?: boolean;
}

export class GatewayError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "GatewayError";
  }
}

/**
 * The gateway could not be reached at all (it is not running, or the network is down), as
 * opposed to answering with an error. Clients say so plainly and retry (#44).
 */
export class GatewayUnreachableError extends GatewayError {
  constructor(
    readonly url: string,
    cause?: unknown,
  ) {
    super(`Can't reach Enzo at ${url.replace(/^https?:\/\//, "")}`);
    this.name = "GatewayUnreachableError";
    this.cause = cause;
  }
}

/** Any fetch-shaped function. Not `typeof fetch`: runtimes (Bun) add members a wrapper lacks. */
export type Fetcher = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export interface GatewayClientOptions {
  baseUrl: string;
  token?: string;
  fetch?: Fetcher;
}

export class GatewayClient {
  readonly #baseUrl: string;
  readonly #token: string | undefined;
  readonly #fetch: Fetcher;

  constructor({ baseUrl, token, fetch: fetchImpl = globalThis.fetch }: GatewayClientOptions) {
    this.#baseUrl = baseUrl.replace(/\/+$/, "");
    this.#token = token;
    // Browsers throw "Illegal invocation" if fetch runs with `this` bound to another object.
    this.#fetch = (input, init) => fetchImpl(input, init);
  }

  async health(signal?: AbortSignal): Promise<Health> {
    const body = await this.#json("GET", "/healthz", undefined, signal);
    if (!isHealth(body)) throw new GatewayError("healthz returned an unexpected body");
    return body;
  }

  brains(): Promise<Brain[]> {
    return this.#json("GET", "/brains") as Promise<Brain[]>;
  }

  /** A new chat; `brain` is a model or tier chosen before its first message; a `temporary`
   * one is not remembered (EZ-09, ADR 0065). */
  createConversation(
    kind: Conversation["kind"] = "main",
    title?: string,
    brain?: string | null,
    temporary = false,
  ): Promise<Conversation> {
    return this.#json("POST", "/conversations", {
      kind,
      ...(title ? { title } : {}),
      ...(brain ? { brain } : {}),
      ...(temporary ? { temporary } : {}),
    }) as Promise<Conversation>;
  }

  /** The main chat first, then past chats with at least one message, most recently active
   * first (#38, ADR 0059). */
  conversations(limit = 30): Promise<ChatSummary[]> {
    return this.#json("GET", `/conversations?limit=${limit}`) as Promise<ChatSummary[]>;
  }

  /** Finds chats by a word said in them or by meaning; never temporary chats or the trash. */
  searchConversations(q: string, limit = 10): Promise<ChatSearch> {
    const query = new URLSearchParams({ q, limit: String(limit) });
    return this.#json("GET", `/conversations/search?${query}`) as Promise<ChatSearch>;
  }

  /** Files to name with "@": the Enzo folder and granted code projects, best match first. */
  findFiles(q: string): Promise<FoundFile[]> {
    return this.#json("GET", `/files?${new URLSearchParams({ q })}`) as Promise<FoundFile[]>;
  }

  async renameConversation(id: string, title: string): Promise<void> {
    await this.#json("PATCH", `/conversations/${enc(id)}`, { title });
  }

  /** The user's main chat, made the first time it is asked for (spec §10.2, ADR 0059). */
  async mainChat(): Promise<string> {
    const found = (await this.#json("POST", "/conversations/main")) as { id: string };
    return found.id;
  }

  /** Makes this chat the main one; the one before stays as an ordinary chat. */
  async pinConversation(id: string): Promise<void> {
    await this.#json("PUT", `/conversations/${enc(id)}/pin`);
  }

  /** Makes a temporary chat an ordinary one: listed, searchable, never deleted (ADR 0065). */
  async keepConversation(id: string): Promise<void> {
    await this.#json("PUT", `/conversations/${enc(id)}/keep`);
  }

  /** A new chat holding this one's first `turns` turns (all of them when left out); the
   * original is untouched (EZ-13, ADR 0063). */
  async forkConversation(
    id: string,
    turns?: number,
  ): Promise<{ id: string; title: string | null }> {
    const body = turns === undefined ? {} : { turns };
    return (await this.#json("POST", `/conversations/${enc(id)}/fork`, body)) as {
      id: string;
      title: string | null;
    };
  }

  /** The chat as Markdown, saved in `~/Enzo/Exports` and kept in the Library (EZ-03, ADR 0069):
   * download it with `file(path)`. */
  async exportConversation(id: string, timezone?: string): Promise<DeliveredFile> {
    const body = timezone ? { timezone } : {};
    return (await this.#json("POST", `/conversations/${enc(id)}/export`, body)) as DeliveredFile;
  }

  /** Moves a chat to the trash: out of the list, never destroyed. */
  async deleteConversation(id: string): Promise<void> {
    await this.#json("DELETE", `/conversations/${enc(id)}`);
  }

  /** Chats in the trash, most recently deleted first (ADR 0018). */
  trashedConversations(limit = 30): Promise<TrashedChat[]> {
    return this.#json("GET", `/conversations/trash?limit=${limit}`) as Promise<TrashedChat[]>;
  }

  /** Deletes a chat in the trash for good, with what only it held (its messages, its long
   * texts, the images only it showed). Memories and files in ~/Enzo stay. Can't be undone:
   * ask the user first. */
  async deleteForever(id: string): Promise<number> {
    const r = (await this.#json("DELETE", `/conversations/trash/${enc(id)}`)) as Erased;
    return r.chats;
  }

  /** Deletes every chat in the trash for good; how many went. Can't be undone: ask first. */
  async emptyTrash(): Promise<number> {
    const r = (await this.#json("DELETE", "/conversations/trash")) as Erased;
    return r.chats;
  }

  /** Takes a chat out of the trash, back in the list as it was. */
  async restoreConversation(id: string): Promise<void> {
    await this.#json("POST", `/conversations/${enc(id)}/restore`);
  }

  /** Reminders and scheduled tasks still to come, soonest first. */
  /** The daily brief, put together now in the user's zone (ADR 0053). */
  brief(timezone?: string): Promise<BriefNow> {
    const query = timezone ? `?timezone=${enc(timezone)}` : "";
    return this.#json("GET", `/brief${query}`) as Promise<BriefNow>;
  }

  /** Draft replies ahead (ADR 0082): whether they are on, and what they need. */
  draftReplies(): Promise<DraftReplies> {
    return this.#json("GET", "/brief/drafts") as Promise<DraftReplies>;
  }

  /** Turn draft replies on or off: the user's own action, like the card's yes in a chat. */
  setDraftReplies(on: boolean): Promise<DraftReplies> {
    return this.#json("PUT", "/brief/drafts", { on }) as Promise<DraftReplies>;
  }

  async scheduled(): Promise<Scheduled[]> {
    const body = (await this.#json("GET", "/scheduled")) as { scheduled: Scheduled[] };
    return body.scheduled;
  }

  async cancelScheduled(id: number): Promise<void> {
    await this.#json("DELETE", `/scheduled/${id}`);
  }

  /** The browsers signed in to the web app, the newest first. */
  webSessions(): Promise<WebSession[]> {
    return this.#json("GET", "/auth/web-sessions") as Promise<WebSession[]>;
  }

  /** Sign one browser out; ending this browser's own signs it out here too. */
  async endWebSession(id: string): Promise<void> {
    await this.#json("DELETE", `/auth/web-sessions/${encodeURIComponent(id)}`);
  }

  /** Sign out every other browser, keeping this one; returns how many ended. */
  async endOtherWebSessions(): Promise<number> {
    const body = (await this.#json("DELETE", "/auth/web-sessions?keep_this=true")) as {
      ended: number;
    };
    return body.ended;
  }

  /** Hold a reminder or task (ADR 0108): it runs nothing until `resumeScheduled`. */
  pauseScheduled(id: number): Promise<Scheduled> {
    return this.#json("POST", `/scheduled/${id}/pause`) as Promise<Scheduled>;
  }

  /** Put a paused one back on its schedule; times that went by while paused are skipped. */
  resumeScheduled(id: number): Promise<Scheduled> {
    return this.#json("POST", `/scheduled/${id}/resume`) as Promise<Scheduled>;
  }

  /** Watches that are on, off or stopped, newest first. */
  async watches(): Promise<Watch[]> {
    const body = (await this.#json("GET", "/watches")) as { watches: Watch[] };
    return body.watches;
  }

  /** Read a watch right now (its dry run), to show the user before turning it on. */
  checkWatch(id: number): Promise<WatchCheck> {
    return this.#json("POST", `/watches/${id}/check`) as Promise<WatchCheck>;
  }

  /** Turn a watch on, from the check the user saw. Only after they said yes. */
  enableWatch(id: number, token: string): Promise<Watch> {
    return this.#json("POST", `/watches/${id}/enable`, { token }) as Promise<Watch>;
  }

  async cancelWatch(id: number): Promise<void> {
    await this.#json("DELETE", `/watches/${id}`);
  }

  /** The reminders and task reports that arrived in a chat, in order. */
  conversationScheduled(id: string): Promise<ScheduledNotice[]> {
    return this.#json("GET", `/conversations/${enc(id)}/scheduled`) as Promise<ScheduledNotice[]>;
  }

  /**
   * Live events while the app is open. Ends if the gateway goes away. `opened` is called once
   * the stream is open: what happened while it was not (a restart) can be caught up then.
   */
  async *events(signal?: AbortSignal, opened?: () => void): AsyncGenerator<GatewayEvent> {
    const res = await this.#request("GET", "/events", undefined, signal);
    if (!res.body) throw new GatewayError("event stream has no body", res.status);
    opened?.();
    for await (const message of this.#read(res.body, signal)) {
      if (
        !["reminder", "task", "helper", "watch", "workflow", "brief", "panel", "chat"].includes(
          message.event,
        )
      )
        continue;
      try {
        yield { kind: message.event, ...JSON.parse(message.data) } as GatewayEvent;
      } catch {
        // a malformed event is skipped, never fatal
      }
    }
  }

  /** Helpers at work first, then the latest that finished. */
  async helpers(): Promise<Helper[]> {
    const body = (await this.#json("GET", "/helpers")) as { helpers: Helper[] };
    return body.helpers;
  }

  /** Stop a helper (and the helpers it handed parts to). False: it was not working any more. */
  async stopHelper(id: number): Promise<{ stopped: boolean; helper: Helper }> {
    return (await this.#json("POST", `/helpers/${id}/stop`)) as {
      stopped: boolean;
      helper: Helper;
    };
  }

  /** The lines about helpers in a chat's timeline, in order. */
  conversationHelpers(id: string): Promise<HelperNotice[]> {
    return this.#json("GET", `/conversations/${enc(id)}/helpers`) as Promise<HelperNotice[]>;
  }

  /** The workflows Enzo knows, and whether each can start now. */
  async workflows(): Promise<Workflow[]> {
    const body = (await this.#json("GET", "/workflows")) as { workflows: Workflow[] };
    return body.workflows;
  }

  /**
   * Start a workflow: its inputs by name, or `text`, all on one line as `/run` takes them. It
   * reports to `conversationId`, or to a new chat of its own. Refused (422) with the reason.
   */
  startWorkflow(
    name: string,
    how: {
      inputs?: Record<string, string | string[]>;
      text?: string;
      conversationId?: string | null;
    },
  ): Promise<WorkflowRun> {
    return this.#json("POST", `/workflows/${enc(name)}/runs`, {
      ...(how.inputs ? { inputs: how.inputs } : {}),
      ...(how.text !== undefined ? { text: how.text } : {}),
      conversation_id: how.conversationId ?? null,
    }) as Promise<WorkflowRun>;
  }

  /** Runs at work first, then the latest that ended. */
  async workflowRuns(limit = 20): Promise<WorkflowRun[]> {
    const body = (await this.#json("GET", `/workflow-runs?limit=${limit}`)) as {
      runs: WorkflowRun[];
    };
    return body.runs;
  }

  /** One run with every step's input, output and agent. */
  workflowRun(id: number): Promise<WorkflowRunDetail> {
    return this.#json("GET", `/workflow-runs/${id}`) as Promise<WorkflowRunDetail>;
  }

  /** Stop a run: its running steps stop at once. False: it was not working any more. */
  stopWorkflowRun(id: number): Promise<{ stopped: boolean; run: WorkflowRun }> {
    return this.#json("POST", `/workflow-runs/${id}/stop`) as Promise<{
      stopped: boolean;
      run: WorkflowRun;
    }>;
  }

  /** The lines about workflow runs in a chat's timeline, in order. */
  conversationWorkflows(id: string): Promise<WorkflowNotice[]> {
    return this.#json("GET", `/conversations/${enc(id)}/workflows`) as Promise<WorkflowNotice[]>;
  }

  /** Everything Enzo remembers, newest first. */
  memories(): Promise<MemoryList> {
    return this.#json("GET", "/memory") as Promise<MemoryList>;
  }

  /** What to ask another assistant (ChatGPT, Claude, Gemini) so its answer can be imported. */
  /** Whether sensitive topics (health, beliefs, politics, sexuality, money owed) are kept out of memory. */
  sensitiveTopics(): Promise<SensitiveTopics> {
    return this.#json("GET", "/memory/sensitive") as Promise<SensitiveTopics>;
  }

  /** Turn that on or off: the user's own action in an app, never the brain's. */
  setSensitiveTopics(on: boolean): Promise<SensitiveTopics> {
    return this.#json("PUT", "/memory/sensitive", { on }) as Promise<SensitiveTopics>;
  }

  async importPrompt(): Promise<string> {
    const { prompt } = (await this.#json("GET", "/memory/import")) as { prompt: string };
    return prompt;
  }

  /** Reads a pasted answer into a card of rows to tick. Saves nothing. */
  async readImport(source: string, paste: string): Promise<ImportRow[]> {
    const { rows } = (await this.#json("POST", "/memory/import", { source, paste })) as {
      rows: ImportRow[];
    };
    return rows;
  }

  /** Saves the picked rows of the same paste (read again by Enzo: a row can't be changed). */
  saveImport(source: string, paste: string, picked: number[]): Promise<Imported> {
    return this.#json("POST", "/memory/import/save", {
      source,
      paste,
      picked,
    }) as Promise<Imported>;
  }

  /** Makes a memory quiet (kept, never brought up unasked) or loud again: the user's own action. */
  setMemoryQuiet(id: number, quiet: boolean): Promise<Remembered> {
    return this.#json("PUT", `/memory/${id}/quiet`, { quiet }) as Promise<Remembered>;
  }

  /** A memory that comes with every message, or only when one is about it: the user's own action. */
  setMemoryAlways(id: number, always: boolean): Promise<Remembered> {
    return this.#json("PUT", `/memory/${id}/always`, { always }) as Promise<Remembered>;
  }

  /** The memory that says what the user is called, or null when they haven't said. */
  async name(): Promise<Remembered | null> {
    const { memory } = (await this.#json("GET", "/memory/name")) as { memory: Remembered | null };
    return memory;
  }

  /** Keeps what the user is called as a memory (in place of an older one): they see it in
   * Memory and can forget it. Refused (422) for anything but a name. */
  async callMe(name: string): Promise<Remembered> {
    const { memory } = (await this.#json("PUT", "/memory/name", { name })) as {
      memory: Remembered;
    };
    return memory;
  }

  /** Forgets a memory for good, with its earlier versions. */
  async forgetMemory(id: number): Promise<void> {
    await this.#json("DELETE", `/memory/${id}`);
  }

  /** The discretion rules that hold in a chat (its own and every chat's); with no chat,
   * the ones for every chat. */
  privacyRules(conversationId?: string | null): Promise<PrivacyRule[]> {
    const query = conversationId ? `?conversation=${enc(conversationId)}` : "";
    return this.#json("GET", `/privacy${query}`) as Promise<PrivacyRule[]>;
  }

  /** Lifts a discretion rule. */
  /** Whether the guided setup was finished on this Enzo. */
  setup(): Promise<SetupStatus> {
    return this.#json("GET", "/setup") as Promise<SetupStatus>;
  }

  /** Remember that the guided setup was finished: later starts open the chat. */
  finishSetup(): Promise<SetupStatus> {
    return this.#json("POST", "/setup/done") as Promise<SetupStatus>;
  }

  /** Check the macOS permissions desktop control needs, in the gateway that will use them. */
  desktopPermissions(): Promise<DesktopPermissions> {
    return this.#json("GET", "/setup/desktop") as Promise<DesktopPermissions>;
  }

  /** Whether a newer Enzo is out (the gateway asks PyPI at most every 12 hours). */
  update(): Promise<UpdateStatus> {
    return this.#json("GET", "/update") as Promise<UpdateStatus>;
  }

  /** Install `version` (the one shown to the user); the gateway then restarts on it. */
  applyUpdate(version: string): Promise<Updated> {
    return this.#json("POST", "/update", { version }) as Promise<Updated>;
  }

  async removePrivacyRule(id: number): Promise<void> {
    await this.#json("DELETE", `/privacy/${id}`);
  }

  /** The code project folders Enzo may work in (ADR 0041). */
  projects(): Promise<Project[]> {
    return this.#json("GET", "/projects") as Promise<Project[]>;
  }

  /** Lets Enzo work in a folder (the user typed it: that is their yes). Refused for home,
   * ~/Library, hidden and system folders, with the reason. */
  grantProject(folder: string): Promise<Project> {
    return this.#json("POST", "/projects", { folder }) as Promise<Project>;
  }

  /** Stops Enzo working in a project, by its number, name or folder. */
  revokeProject(which: string | number): Promise<Project> {
    return this.#json("DELETE", `/projects/${enc(String(which))}`) as Promise<Project>;
  }

  /** Open goals (due soonest first), or closed ones (done and given up, newest first). */
  goals(which: "open" | "closed" = "open"): Promise<GoalList> {
    return this.#json("GET", `/goals?which=${which}`) as Promise<GoalList>;
  }

  /** Open ideas (newest first), or started and dismissed ones (ADR 0059). */
  ideas(which: "open" | "closed" = "open"): Promise<Idea[]> {
    return this.#json("GET", `/ideas?which=${which}`) as Promise<Idea[]>;
  }

  /** Keeps the user's own idea. */
  addIdea(text: string): Promise<Idea> {
    return this.#json("POST", "/ideas", { text }) as Promise<Idea>;
  }

  /** Started (the user is doing it now) or dismissed (no longer wanted). */
  closeIdea(id: number, status: "started" | "dismissed"): Promise<Idea> {
    return this.#json("PATCH", `/ideas/${id}`, { status }) as Promise<Idea>;
  }

  /** What images and videos cost today, the daily limit, and what was made (ADR 0045). */
  media(): Promise<MediaOverview> {
    return this.#json("GET", "/media") as Promise<MediaOverview>;
  }

  /** Sets the daily limit for images and videos in US dollars; null turns it off. */
  setMediaLimit(dailyUsd: number | null): Promise<MediaOverview> {
    return this.#json("PUT", "/media/limit", { daily_usd: dailyUsd }) as Promise<MediaOverview>;
  }

  /** Everyone Enzo knows, by name, with their open tracked items. */
  people(): Promise<PeopleList> {
    return this.#json("GET", "/people") as Promise<PeopleList>;
  }

  /** One person with every fact and where it came from, ties, links and tracked items. */
  person(id: number): Promise<Person> {
    return this.#json("GET", `/people/${id}`) as Promise<Person>;
  }

  /** Open tracked items (due soonest first), or closed ones (newest first). */
  async tracked(which: "open" | "closed" = "open"): Promise<TrackedItem[]> {
    const out = (await this.#json("GET", `/tracked?which=${which}`)) as { items: TrackedItem[] };
    return out.items;
  }

  conversation(id: string): Promise<Conversation> {
    return this.#json("GET", `/conversations/${enc(id)}`) as Promise<Conversation>;
  }

  /** Pin a model or a tier (`fast`, `balanced`, `powerful`); `null` is automatic routing. */
  async chooseBrain(id: string, brain: string | null): Promise<void> {
    await this.#json("PUT", `/conversations/${enc(id)}/brain`, { brain });
  }

  messages(id: string): Promise<StoredMessage[]> {
    return this.#json("GET", `/conversations/${enc(id)}/messages`) as Promise<StoredMessage[]>;
  }

  /** How full this chat is (EZ-12); null when no model account is connected. */
  context(id: string): Promise<ContextUse | null> {
    return this.#json("GET", `/conversations/${enc(id)}/context`) as Promise<ContextUse | null>;
  }

  /** What this chat used: tokens, cost or plan, models, time (#49). */
  usage(id: string): Promise<ConversationUsage> {
    return this.#json("GET", `/conversations/${enc(id)}/usage`) as Promise<ConversationUsage>;
  }

  /** Stop the reply being written in this conversation (#46). False: none was running. */
  async stop(
    id: string,
    { replyOnly = false, turn }: { replyOnly?: boolean; turn?: string } = {},
  ): Promise<boolean> {
    const said = { ...(replyOnly ? { reply_only: true } : {}), ...(turn ? { turn } : {}) };
    const body = Object.keys(said).length ? said : undefined;
    const out = (await this.#json("POST", `/conversations/${enc(id)}/stop`, body)) as {
      stopping: boolean;
    };
    return out.stopping;
  }

  /** `session`: approve this and the same kind of action in this chat for the session (ADR 0049). */
  async decide(id: string, approvalId: string, approved: boolean, session = false): Promise<void> {
    await this.#json(
      "POST",
      `/conversations/${enc(id)}/approvals/${enc(approvalId)}`,
      session ? { approved, scope: "session" } : { approved },
    );
  }

  /** Answer a one-time sign-in card (reference-app gap 2): the gateway holds the details in memory for
   * the approved step, which fills them once. A plain `decide` yes on such a card is refused. */
  async signInOnce(
    id: string,
    approvalId: string,
    username: string,
    password: string,
  ): Promise<void> {
    await this.#json("POST", `/conversations/${enc(id)}/approvals/${enc(approvalId)}/login`, {
      username,
      password,
    });
  }

  /** About you: the user's standing instructions (ADR 0061). */
  about(): Promise<AboutYou> {
    return this.#json("GET", "/about") as Promise<AboutYou>;
  }

  /** Save the user's words (empty removes them). Refused (409) when the file changed since
   * `seen`, or (422) when it holds a secret or is too long: the error says why. */
  saveAbout(text: string, seen: string | null): Promise<AboutYou> {
    return this.#json("PUT", "/about", { text, seen }) as Promise<AboutYou>;
  }

  /** The file, opened in the computer's editor when there is one. */
  openAbout(): Promise<{ location: string; opened: boolean }> {
    return this.#json("POST", "/about/open") as Promise<{ location: string; opened: boolean }>;
  }

  /** Enzo's persona: its name and character (ADR 0081). */
  persona(): Promise<Persona> {
    return this.#json("GET", "/persona") as Promise<Persona>;
  }

  /** Save a new name, a new preset, or both. Refused (422) with a reason: a name that can't be
   * used, an unknown preset, or "own" picked while the user's words are missing. */
  choosePersona(edit: PersonaEdit): Promise<Persona> {
    return this.#json("PUT", "/persona", edit) as Promise<Persona>;
  }

  /** Save the user's own words for Enzo's character (empty removes them); refused like
   * `saveAbout` (409 changed since `seen`, 422 a secret or too long). */
  savePersonaWords(text: string, seen: string | null): Promise<Persona> {
    return this.#json("PUT", "/persona/words", { text, seen }) as Promise<Persona>;
  }

  /** The words' file, opened in the computer's editor when there is one. */
  openPersona(): Promise<{ location: string; opened: boolean }> {
    return this.#json("POST", "/persona/open") as Promise<{ location: string; opened: boolean }>;
  }

  /** The MCP servers the user added (ADR 0062). */
  connectors(): Promise<Connector[]> {
    return this.#json("GET", "/connectors") as Promise<Connector[]>;
  }

  /** Connect and list a server's tools; nothing is saved. A key goes in `key`, never in chat. */
  checkConnector(spec: ConnectorSpec, key: string | null): Promise<ConnectorPreview> {
    return this.#json("POST", "/connectors/check", {
      ...spec,
      key,
    }) as Promise<ConnectorPreview>;
  }

  /** Connect again, then save the server and offer its tools (its key goes to the vault). */
  /** ``reads``: the tools the preview showed as only reading; no other tool runs unasked. */
  addConnector(spec: ConnectorSpec, key: string | null, reads: string[]): Promise<Connector> {
    return this.#json("POST", "/connectors", { ...spec, key, reads }) as Promise<Connector>;
  }

  /** Connect a saved server again (ends a stop for a rejected key or a rate limit). */
  recheckConnector(name: string): Promise<Connector> {
    return this.#json("POST", `/connectors/${enc(name)}/check`) as Promise<Connector>;
  }

  /**
   * Start signing in to a server that is not saved yet (ADR 0098); poll `connectorSignIn`. `add`:
   * Connect was pressed for a service Enzo offers, so it is added once signed in (ADR 0120).
   */
  startConnectorSignIn(
    spec: ConnectorSpec,
    { add = false }: { add?: boolean } = {},
  ): Promise<ConnectorSignInStart> {
    return this.#json(
      "POST",
      "/connectors/sign-in",
      add ? { ...spec, add } : spec,
    ) as Promise<ConnectorSignInStart>;
  }

  /** Sign in again to a saved server whose sign-in ran out (what `/connectors check` does). */
  signInAgainConnector(name: string): Promise<ConnectorSignInStart> {
    return this.#json("POST", `/connectors/${enc(name)}/sign-in`) as Promise<ConnectorSignInStart>;
  }

  connectorSignIn(loginId: string): Promise<ConnectorSignInStatus> {
    return this.#json(
      "GET",
      `/connectors/sign-in/${enc(loginId)}`,
    ) as Promise<ConnectorSignInStatus>;
  }

  /** The user changed their mind: the page left open in the browser then connects nothing. */
  cancelConnectorSignIn(loginId: string): Promise<ConnectorSignInStatus> {
    return this.#json(
      "DELETE",
      `/connectors/sign-in/${enc(loginId)}`,
    ) as Promise<ConnectorSignInStatus>;
  }

  /** Remove a server, its key and its tools. */
  /** Turn one of a server's tools on or off: an off tool is never offered to the model. */
  setConnectorTool(name: string, tool: string, on: boolean): Promise<Connector> {
    return this.#json("PUT", `/connectors/${enc(name)}/tools/${enc(tool)}`, {
      on,
    }) as Promise<Connector>;
  }

  async removeConnector(name: string): Promise<void> {
    await this.#json("DELETE", `/connectors/${enc(name)}`);
  }

  /** The playbooks Enzo follows: the user's own over the built-ins (ADR 0050). */
  playbooks(): Promise<PlaybookList> {
    return this.#json("GET", "/playbooks") as Promise<PlaybookList>;
  }

  playbook(name: string): Promise<PlaybookText> {
    return this.#json("GET", `/playbooks/${enc(name)}`) as Promise<PlaybookText>;
  }

  /** Save the user's own edit (a built-in becomes their copy). Refused (409) when the file
   * changed since `seen`, or (422) when it would not load: the error says why. */
  savePlaybook(name: string, text: string, seen: string | null): Promise<PlaybookText> {
    return this.#json("PUT", `/playbooks/${enc(name)}`, { text, seen }) as Promise<PlaybookText>;
  }

  /** The user's own file for it (a copy of a built-in first), opened in the computer's editor
   * when there is one. */
  openPlaybook(name: string): Promise<{ location: string; opened: boolean }> {
    return this.#json("POST", `/playbooks/${enc(name)}/open`) as Promise<{
      location: string;
      opened: boolean;
    }>;
  }

  /** Delete the user's own file (a built-in cannot be deleted). With `seen` (the hash the app
   * showed), only if the file is still that one: else HTTP 409, nothing deleted. */
  async deletePlaybook(name: string, seen?: string | null): Promise<void> {
    const query = seen ? `?seen=${enc(seen)}` : "";
    await this.#json("DELETE", `/playbooks/${enc(name)}${query}`);
  }

  /** What the user approved for this session in this chat, oldest first (ADR 0049). */
  sessionApprovals(id: string): Promise<SessionApproval[]> {
    return this.#json("GET", `/conversations/${enc(id)}/session-approvals`) as Promise<
      SessionApproval[]
    >;
  }

  /** Stop one: Enzo asks for that kind of action again. */
  async revokeSessionApproval(id: string, approvalId: string): Promise<void> {
    await this.#json("DELETE", `/conversations/${enc(id)}/session-approvals/${enc(approvalId)}`);
  }

  connections(): Promise<ProviderConnection[]> {
    return this.#json("GET", "/connections") as Promise<ProviderConnection[]>;
  }

  /** Checks the key with the provider, then saves it in the gateway's vault. */
  connect(provider: string, apiKey: string): Promise<Connected> {
    return this.#json("PUT", `/connections/${enc(provider)}`, {
      api_key: apiKey,
    }) as Promise<Connected>;
  }

  disconnect(provider: string): Promise<Disconnected> {
    return this.#json("DELETE", `/connections/${enc(provider)}`) as Promise<Disconnected>;
  }

  /** Start Sign in with ChatGPT; `newAccount` adds another ChatGPT account. */
  startChatGPTSignIn(newAccount = false): Promise<ChatGPTSignInStart> {
    return this.#json("POST", "/connections/openai/chatgpt", {
      new_account: newAccount,
    }) as Promise<ChatGPTSignInStart>;
  }

  chatGPTSignIn(loginId: string): Promise<ChatGPTSignInStatus> {
    return this.#json(
      "GET",
      `/connections/openai/chatgpt/${enc(loginId)}`,
    ) as Promise<ChatGPTSignInStatus>;
  }

  /** The user changed their mind: the page left open in the browser then connects nothing. */
  cancelChatGPTSignIn(loginId: string): Promise<ChatGPTSignInStatus> {
    return this.#json(
      "DELETE",
      `/connections/openai/chatgpt/${enc(loginId)}`,
    ) as Promise<ChatGPTSignInStatus>;
  }

  /** Start Sign in with Google (Gmail, Calendar); `needs_client` asks for the user's own client. */
  startGoogleSignIn(access: GoogleAccess = "full"): Promise<GoogleSignInStart> {
    return this.#json("POST", "/connections/google/sign-in", {
      access,
    }) as Promise<GoogleSignInStart>;
  }

  googleSignIn(loginId: string): Promise<GoogleSignInStatus> {
    return this.#json(
      "GET",
      `/connections/google/sign-in/${enc(loginId)}`,
    ) as Promise<GoogleSignInStatus>;
  }

  /** The user changed their mind: the page left open in the browser then connects nothing. */
  cancelGoogleSignIn(loginId: string): Promise<GoogleSignInStatus> {
    return this.#json(
      "DELETE",
      `/connections/google/sign-in/${enc(loginId)}`,
    ) as Promise<GoogleSignInStatus>;
  }

  /** Keep the user's own Google OAuth client (the downloaded file's text) in the vault. */
  async setGoogleClient(client: string): Promise<void> {
    await this.#json("PUT", "/connections/google/client", { client });
  }

  /** Forget the user's own Google client: signing in uses Enzo's again. Ends a sign-in made with it. */
  async forgetGoogleClient(): Promise<void> {
    await this.#json("DELETE", "/connections/google/client");
  }

  /** Start Sign in with Tavily (web search limits): open `url`, then poll by `login_id`. */
  startTavilySignIn(): Promise<TavilySignInStart> {
    return this.#json("POST", "/connections/tavily/sign-in") as Promise<TavilySignInStart>;
  }

  tavilySignIn(loginId: string): Promise<TavilySignInStatus> {
    return this.#json(
      "GET",
      `/connections/tavily/sign-in/${enc(loginId)}`,
    ) as Promise<TavilySignInStatus>;
  }

  /** The user changed their mind: the page left open in the browser then connects nothing. */
  cancelTavilySignIn(loginId: string): Promise<TavilySignInStatus> {
    return this.#json(
      "DELETE",
      `/connections/tavily/sign-in/${enc(loginId)}`,
    ) as Promise<TavilySignInStatus>;
  }

  /**
   * Start Sign in with GitHub, then poll by `login_id`. `browser`: the user's browser runs on the
   * computer running Enzo, so GitHub can send it back there; otherwise the answer is a code to type.
   */
  startGitHubSignIn(browser = false): Promise<GitHubSignInStart> {
    return this.#json("POST", "/connections/github/sign-in", {
      browser,
    }) as Promise<GitHubSignInStart>;
  }

  gitHubSignIn(loginId: string): Promise<GitHubSignInStatus> {
    return this.#json(
      "POST",
      `/connections/github/sign-in/${enc(loginId)}`,
    ) as Promise<GitHubSignInStatus>;
  }

  cancelGitHubSignIn(loginId: string): Promise<GitHubSignInStatus> {
    return this.#json(
      "DELETE",
      `/connections/github/sign-in/${enc(loginId)}`,
    ) as Promise<GitHubSignInStatus>;
  }

  /**
   * Keep an image for a message: the gateway reads its real type from the bytes, strips its
   * metadata (camera, GPS) and answers with the id to send. The name never goes in the URL.
   */
  async uploadImage(
    data: Blob | ArrayBuffer | Uint8Array,
    { source = "pasted", name, type }: { source?: ImageSource; name?: string; type?: string } = {},
  ): Promise<UploadedImage> {
    const headers: Record<string, string> = {
      "content-type": type || "application/octet-stream",
      "x-enzo-image-source": source,
    };
    if (name) headers["x-enzo-image-name"] = encodeURIComponent(name);
    const res = await this.#request("POST", "/images", data, undefined, headers);
    return (await res.json()) as UploadedImage;
  }

  checkConnection(provider: string): Promise<ConnectionCheck> {
    return this.#json("POST", `/connections/${enc(provider)}/check`) as Promise<ConnectionCheck>;
  }

  send(
    id: string,
    message: string,
    context: TurnContext = {},
    signal?: AbortSignal,
    /** Called once Enzo has the message: it is saved, and the next one can be sent. */
    accepted?: () => void,
  ): AsyncGenerator<AgentEvent> {
    const said = { message, ...context };
    return this.#stream("POST", `/conversations/${enc(id)}/turns`, said, signal, accepted);
  }

  /** Put a message in the chat's line while Enzo works (ADR 0117). Resolves once it is saved;
   * whoever follows the chat sees what becomes of it. */
  async queue(id: string, message: string, context: TurnContext & { id: string }): Promise<void> {
    const res = await this.#request("POST", `/conversations/${enc(id)}/turns`, {
      message,
      ...context,
    });
    await res.body?.cancel().catch(() => {}); // only this window's look at it ends
  }

  /** Take a waiting message out of the line. Null: Enzo has it already. */
  async takeBack(id: string, message: string): Promise<WaitingMessage | null> {
    const path = `/conversations/${enc(id)}/waiting/${enc(message)}`;
    try {
      return (await this.#json("DELETE", path)) as WaitingMessage;
    } catch (e: unknown) {
      if (e instanceof GatewayError && e.status === 409) return null;
      throw e;
    }
  }

  /** The order the waiting messages go in; one that is not named goes after those that are. */
  async reorderWaiting(id: string, order: string[]): Promise<void> {
    await this.#json("PUT", `/conversations/${enc(id)}/waiting`, { order });
  }

  /** The reply that runs in this chat, for a window that has read `messages` of it: from there
   * on, then as it happens. Nothing runs (it just ended): only `answered`. */
  live(id: string, messages: number, signal?: AbortSignal): AsyncGenerator<AgentEvent> {
    const path = `/conversations/${enc(id)}/live?messages=${messages}`;
    return this.#stream("GET", path, undefined, signal);
  }

  resume(id: string, signal?: AbortSignal): AsyncGenerator<AgentEvent> {
    return this.#stream("POST", `/conversations/${enc(id)}/resume`, undefined, signal);
  }

  /** What Enzo did on its own in every chat, newest first, with what is new (spec §10.1). */
  feed(limit?: number): Promise<Feed> {
    return this.#json("GET", `/feed${limit ? `?limit=${limit}` : ""}`) as Promise<Feed>;
  }

  /** Everything Home draws, in one request (ADR 0101). `timezone`: the app's zone, for the brief. */
  home(timezone?: string): Promise<Home> {
    const query = timezone ? `?timezone=${enc(timezone)}` : "";
    return this.#json("GET", `/home${query}`) as Promise<Home>;
  }

  /** Take a card off Home's "Happened" band, for good. */
  async dismissHappened(key: string): Promise<void> {
    await this.#json("POST", `/home/happened/${enc(key)}/dismiss`);
  }

  /** Take a connection card off Home for 30 days (`service`: google, github or model). */
  async dismissConnect(service: string): Promise<void> {
    await this.#json("POST", `/home/connect/${enc(service)}/dismiss`);
  }

  /** Hide a panel from Home: a built-in one (goals, ideas, saved, automations) or one the user made (its number). */
  async hidePanel(key: string): Promise<void> {
    await this.#json("POST", `/home/panels/${enc(key)}/hide`);
  }

  /** Show a hidden panel again. */
  async showPanel(key: string): Promise<void> {
    await this.#json("POST", `/home/panels/${enc(key)}/show`);
  }

  /** How the user arranged Home's panels: every panel's key in the order shown, and the keys of
   * the ones shown wide. Home lists the panels in this order from then on, in every app. */
  async saveHomeLayout(order: string[], wide: string[]): Promise<void> {
    await this.#json("PUT", "/home/layout", { order, wide });
  }

  /** Where the user is, for Home's weather panel: send it only when they press Share (Enzo
   * rounds it to about a kilometre and asks Open-Meteo for the weather there). */
  async shareLocation(
    latitude: number,
    longitude: number,
    unit: "fahrenheit" | "celsius" = "fahrenheit",
  ): Promise<void> {
    await this.#json("POST", "/home/weather/location", { latitude, longitude, unit });
  }

  /** Forget the shared location: the weather panel asks again. */
  async forgetLocation(): Promise<void> {
    await this.#json("DELETE", "/home/weather/location");
  }

  /** The user's yes to a panel preview: only the preview's own token turns it on (ADR 0101 #6). */
  addPanel(id: number, token: string): Promise<Panel> {
    return this.#json("POST", `/panels/${id}/add`, { token }) as Promise<Panel>;
  }

  /** Run a panel now, in the background: Home redraws on its `panel` event. */
  refreshPanel(id: number): Promise<Panel> {
    return this.#json("POST", `/panels/${id}/refresh`) as Promise<Panel>;
  }

  /** Move a panel one place up or down among the user's own. */
  movePanel(id: number, move: "up" | "down"): Promise<Panel> {
    return this.#json("PATCH", `/panels/${id}`, { move }) as Promise<Panel>;
  }

  /** Take a panel off Home and stop its refreshes; its chat stays. */
  async deletePanel(id: number): Promise<void> {
    await this.#json("DELETE", `/panels/${id}`);
  }

  /** What Enzo spent on models across every chat over `days` days (spec §13); days end at
   * midnight in `zone`. */
  /** Phone pings through ntfy (ADR 0083): whether they are on, and the topic to subscribe to. */
  phone(): Promise<PhonePings> {
    return this.#json("GET", "/phone") as Promise<PhonePings>;
  }

  /** Turn phone pings on, with the user's own ntfy server or the one set before; a server that
   * is not https:// (or this computer) is refused (422) with a reason. */
  phoneOn(server?: string): Promise<PhonePings> {
    return this.#json("PUT", "/phone", server ? { server } : {}) as Promise<PhonePings>;
  }

  /** Turn phone pings off: the topic is forgotten. */
  phoneOff(): Promise<PhonePings> {
    return this.#json("DELETE", "/phone") as Promise<PhonePings>;
  }

  /** Send "Enzo test ping" to the phone. */
  async phoneTest(): Promise<boolean> {
    const body = (await this.#json("POST", "/phone/test")) as { sent: boolean };
    return body.sent;
  }

  /** The login vault (ADR 0093): set up or not, locked or not, and the logins (no passwords). */
  logins(): Promise<LoginVault> {
    return this.#json("GET", "/logins") as Promise<LoginVault>;
  }

  /** Create the vault, once, with a passphrase of at least 12 characters (422 otherwise). */
  loginsSetup(passphrase: string): Promise<LoginVault> {
    return this.#json("POST", "/logins/setup", { passphrase }) as Promise<LoginVault>;
  }

  /** Unlock with the passphrase; five wrong ones in a row are refused for a minute (429). */
  loginsUnlock(passphrase: string): Promise<LoginVault> {
    return this.#json("POST", "/logins/unlock", { passphrase }) as Promise<LoginVault>;
  }

  /** Lock the vault now: the key is forgotten. */
  loginsLock(): Promise<LoginVault> {
    return this.#json("POST", "/logins/lock") as Promise<LoginVault>;
  }

  /** Save a login (the vault must be unlocked: 423 otherwise). */
  loginAdd(
    site: string,
    username: string,
    password: string,
    method: LoginMethod = "password",
  ): Promise<SavedLogin> {
    // A password login is sent as before, so an older gateway still takes it.
    const body = method === "password" ? { site, username, password } : { site, username, method };
    return this.#json("POST", "/logins", body) as Promise<SavedLogin>;
  }

  /** Forget a login; works while the vault is locked. */
  loginDelete(id: string): Promise<LoginVault> {
    return this.#json("DELETE", `/logins/${encodeURIComponent(id)}`) as Promise<LoginVault>;
  }

  /** Quiet hours (ADR 0071). */
  quiet(): Promise<QuietHours> {
    return this.#json("GET", "/quiet") as Promise<QuietHours>;
  }

  /** Set quiet hours, like ("22:00", "07:30"); a bad time is refused (422) with a reason. */
  setQuiet(start: string, end: string): Promise<QuietHours> {
    return this.#json("PUT", "/quiet", { start, end }) as Promise<QuietHours>;
  }

  /** Set the quiet days ("sat", "sun"; none is []); the window and kinds stay. */
  setQuietDays(days: string[]): Promise<QuietHours> {
    return this.#json("PUT", "/quiet", { days }) as Promise<QuietHours>;
  }

  /** Set which kinds of report are Feed only; the window and days stay. */
  setQuietFeedOnly(kinds: string[]): Promise<QuietHours> {
    return this.#json("PUT", "/quiet", { feed_only: kinds }) as Promise<QuietHours>;
  }

  /** No quiet hours, quiet days or Feed-only kinds from now on. */
  quietOff(): Promise<QuietHours> {
    return this.#json("DELETE", "/quiet") as Promise<QuietHours>;
  }

  spending(zone: string, days = 30): Promise<Spending> {
    const q = new URLSearchParams({ zone, days: String(days) });
    return this.#json("GET", `/usage?${q}`) as Promise<Spending>;
  }

  /** The most Enzo spends on models in a day before it asks (ADR 0125). */
  dailyLimit(): Promise<DailyLimit> {
    return this.#json("GET", "/usage/limit") as Promise<DailyLimit>;
  }

  /** Sets it in US dollars; null turns it off. */
  setDailyLimit(dailyUsd: number | null): Promise<DailyLimit> {
    return this.#json("PUT", "/usage/limit", { daily_usd: dailyUsd }) as Promise<DailyLimit>;
  }

  /** The user saw the feed up to `until` (the newest item shown): what came later stays new. */
  feedSeen(until: string): Promise<Feed> {
    return this.#json("POST", "/feed/seen", { until }) as Promise<Feed>;
  }

  /** Whether voice notes work, with whose account and at what price (ADR 0052). */
  voice(): Promise<VoiceStatus> {
    return this.#json("GET", "/voice") as Promise<VoiceStatus>;
  }

  /**
   * A recording becomes text with the user's own account; the gateway reads its type from the
   * bytes and keeps neither the audio nor the words.
   */
  async transcribe(data: Blob | ArrayBuffer | Uint8Array): Promise<VoiceTranscript> {
    const headers = { "content-type": "application/octet-stream" };
    const res = await this.#request("POST", "/voice", data, undefined, headers);
    return (await res.json()) as VoiceTranscript;
  }

  /** What the Library holds, newest first; `query` searches titles, places and text. */
  library(query?: string, kind?: LibraryKind): Promise<LibraryList> {
    const params = new URLSearchParams();
    if (query?.trim()) params.set("q", query.trim());
    if (kind) params.set("kind", kind);
    const qs = params.toString();
    return this.#json("GET", `/library${qs ? `?${qs}` : ""}`) as Promise<LibraryList>;
  }

  /** Keep a file from the Enzo folder in the Library. */
  keepInLibrary(path: string): Promise<LibraryItem> {
    return this.#json("POST", "/library", { path }) as Promise<LibraryItem>;
  }

  /** An item's text as it is now. */
  libraryText(id: number): Promise<LibraryText> {
    return this.#json("GET", `/library/${id}/text`) as Promise<LibraryText>;
  }

  /** Out of the Library, and its file to the trash (recoverable). */
  removeFromLibrary(id: number): Promise<LibraryItem> {
    return this.#json("DELETE", `/library/${id}`) as Promise<LibraryItem>;
  }

  /**
   * A document the user drops in (PDF, Word, text): saved in the Enzo folder under
   * Documents/, where Enzo reads it. The name never goes in the URL.
   */
  async uploadDocument(
    data: Blob | ArrayBuffer | Uint8Array | ReadableStream<Uint8Array>,
    { name, type, temporary = false }: { name: string; type?: string; temporary?: boolean },
  ): Promise<DeliveredFile> {
    const headers: Record<string, string> = {
      "content-type": type || "application/octet-stream",
      "x-enzo-file-name": encodeURIComponent(name),
    };
    // In a temporary chat (ADR 0065) the file is saved but never kept in the Library.
    const path = temporary ? "/documents?temporary=true" : "/documents";
    const res = await this.#request("POST", path, data, undefined, headers);
    return (await res.json()) as DeliveredFile;
  }

  /** A file from the user's Enzo folder that a reply made (ADR 0038), to save. */
  /** An image kept with `uploadImage`, by its id: the clean copy, for showing an old chat. */
  async image(id: string): Promise<Blob> {
    const res = await this.#request("GET", `/images/${enc(id)}`);
    return res.blob();
  }

  async file(path: string): Promise<Blob> {
    const where = path.split("/").map(enc).join("/");
    const res = await this.#request("GET", `/files/${where}`);
    return res.blob();
  }

  /**
   * The page of the chat's browser task as it is now, a PNG (ADR 0099), or null when the chat has
   * no browser task. A busy step, a page outside the approved sites or asking too fast throws.
   */
  async browserPreview(conversationId: string): Promise<Blob | null> {
    const id = encodeURIComponent(conversationId);
    try {
      const res = await this.#request("GET", `/conversations/${id}/browser/preview`);
      return await res.blob();
    } catch (err) {
      if (err instanceof GatewayError && err.status === 404) return null;
      throw err;
    }
  }

  /**
   * Take control of the chat's browser for a step only the user can do (ADR 0111). Works only from
   * the web app (the browser sends its Origin). Keep `control` in memory: every frame, input and
   * hand back needs it. 409: someone has control already, or Enzo is mid-step.
   */
  takeBrowserControl(conversationId: string): Promise<BrowserControl> {
    const id = encodeURIComponent(conversationId);
    return this.#json("POST", `/conversations/${id}/browser/control`) as Promise<BrowserControl>;
  }

  /** Whether someone has control of the chat's browser now; never the control id. */
  browserControlState(conversationId: string): Promise<BrowserControlState> {
    const id = encodeURIComponent(conversationId);
    return this.#json(
      "GET",
      `/conversations/${id}/browser/control`,
    ) as Promise<BrowserControlState>;
  }

  /**
   * The page while the user has control, a PNG in CSS pixels with password, card and code boxes
   * blacked out. 409: the page is off the approved sites, or control has ended. 429: too soon.
   */
  async browserControlFrame(conversationId: string, control: string): Promise<Blob> {
    const id = encodeURIComponent(conversationId);
    const q = new URLSearchParams({ control });
    const res = await this.#request("GET", `/conversations/${id}/browser/control/frame?${q}`);
    return res.blob();
  }

  /** One click, key, piece of text, scroll or Back, in the frame's CSS pixels. */
  async browserControlInput(
    conversationId: string,
    control: string,
    input: BrowserInput,
  ): Promise<void> {
    const id = encodeURIComponent(conversationId);
    await this.#json("POST", `/conversations/${id}/browser/control/input`, { ...input, control });
  }

  /** Hand the browser back to Enzo. False when nobody had control (it had already ended). */
  async handBackBrowser(conversationId: string): Promise<boolean> {
    const id = encodeURIComponent(conversationId);
    try {
      await this.#json("DELETE", `/conversations/${id}/browser/control`);
      return true;
    } catch (err) {
      if (err instanceof GatewayError && err.status === 404) return false;
      throw err;
    }
  }

  async *#stream(
    method: string,
    path: string,
    body: unknown,
    signal?: AbortSignal,
    opened?: () => void,
  ): AsyncGenerator<AgentEvent> {
    const res = await this.#request(method, path, body, signal);
    opened?.();
    if (!res.body) throw new GatewayError("stream response has no body", res.status);
    for await (const message of this.#read(res.body, signal)) {
      const event = toAgentEvent(message.event, message.data);
      if (event) yield event;
    }
  }

  /** A stream's messages. The gateway going away mid-stream (the socket closed or reset) is the
   * same as not reaching it, said plainly, never in the socket's own words (#421). */
  async *#read(body: ReadableStream<Uint8Array>, signal?: AbortSignal) {
    try {
      yield* parseSse(body);
    } catch (e: unknown) {
      if (signal?.aborted || e instanceof GatewayError) throw e;
      throw new GatewayUnreachableError(this.#baseUrl, e);
    }
  }

  async #json(
    method: string,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
  ): Promise<unknown> {
    const res = await this.#request(method, path, body, signal);
    return res.status === 204 ? undefined : res.json();
  }

  async #request(
    method: string,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
    /** Set: `body` is sent as it is (raw bytes), with these headers. */
    raw?: Record<string, string>,
  ): Promise<Response> {
    const headers: Record<string, string> = { ...raw };
    if (body !== undefined && !raw) headers["content-type"] = "application/json";
    if (this.#token) headers.authorization = `Bearer ${this.#token}`;
    const init: RequestInit = { method, headers };
    if (body !== undefined) init.body = raw ? (body as BodyInit) : JSON.stringify(body);
    // The fetch standard requires it for a stream body: sent as it is read (a recording).
    if (body instanceof ReadableStream) (init as RequestInit & { duplex: "half" }).duplex = "half";
    if (signal) init.signal = signal;
    let res: Response;
    try {
      res = await this.#fetch(`${this.#baseUrl}${path}`, init);
    } catch (e: unknown) {
      if (signal?.aborted) throw e; // the caller stopped it: not a connection problem
      throw new GatewayUnreachableError(this.#baseUrl, e);
    }
    if (!res.ok) throw new GatewayError(await describe(res, path), res.status);
    return res;
  }
}

async function describe(res: Response, path: string): Promise<string> {
  let detail = "";
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") detail = `: ${body.detail}`;
    else if (Array.isArray(body.detail)) detail = `: ${body.detail.map(fieldError).join("; ")}`;
  } catch {
    // non-JSON error body: status alone is still a useful message
  }
  return `${path.startsWith("/healthz") ? "healthz" : path} failed: HTTP ${res.status}${detail}`;
}

/** A validation error as "field: reason". The gateway never includes the submitted value. */
function fieldError(e: unknown): string {
  const o = (typeof e === "object" && e !== null ? e : {}) as { loc?: unknown; msg?: unknown };
  const loc = Array.isArray(o.loc) ? o.loc.filter((x) => x !== "body").join(".") : "";
  const msg = typeof o.msg === "string" ? o.msg : "invalid";
  return loc ? `${loc}: ${msg}` : msg;
}

function enc(segment: string): string {
  return encodeURIComponent(segment);
}

function isHealth(v: unknown): v is Health {
  if (typeof v !== "object" || v === null) return false;
  const o = v as Record<string, unknown>;
  return o.status === "ok" && typeof o.version === "string" && typeof o.env === "string";
}
