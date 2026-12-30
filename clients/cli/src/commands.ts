import {
  type AboutClient,
  type AccountsClient,
  type ApprovalsClient,
  CHATGPT_USAGE_URL,
  type ChatClient,
  type ChatsClient,
  type ConnectorsClient,
  type ConnectorToolsClient,
  type ContextClient,
  commandWords,
  contextLines,
  DEFAULT_NAME,
  dailyLimitWords,
  dayWords,
  describeCatalog,
  describeChoice,
  describeConnection,
  dollarWords,
  FACE,
  type FeedClient,
  formatDuration,
  formatMoney,
  formatTokens,
  GITHUB_APPLICATIONS_URL,
  GITHUB_MANUAL,
  GOOGLE_PERMISSIONS_URL,
  type GoalsClient,
  type HelpersClient,
  type IdeasClient,
  type ImportClient,
  keyHelp,
  type LibraryClient,
  type LoginsClient,
  localZone,
  loginsWords,
  type MediaClient,
  type MemoryClient,
  MIN_PASSPHRASE,
  offerWords,
  type PeopleClient,
  type PersonaClient,
  type PlaybooksClient,
  POPULAR,
  type PrivacyClient,
  type ProjectsClient,
  phoneWords,
  popular,
  type QuietClient,
  quietCommand,
  reasonOf,
  removedWords,
  resolveChoice,
  type ScheduleClient,
  type SpendingClient,
  signInEnded,
  spendTokens,
  spendWords,
  spentChatName,
  TAVILY_ACCOUNT_URL,
  TAVILY_MANUAL,
  type TrashClient,
  toolsWord,
  typedLimit,
  type WorkflowsClient,
} from "@enzo/chat";
import type {
  AboutYou,
  Connector,
  ConnectorPreview,
  ConnectorSpec,
  ContextUse,
  Disconnected,
  Goal,
  GoalList,
  GoogleAccess,
  Helper,
  Idea,
  ImportRow,
  MediaOverview,
  MemoryList,
  PeopleList,
  Person,
  Persona,
  PlaybookList,
  PrivacyRule,
  Project,
  Remembered,
  Scheduled,
  SessionApproval,
  Spend,
  Spending,
  TrackedItem,
  Watch,
  WatchCheck,
  Workflow,
  WorkflowRun,
  WorkflowRunDetail,
  WorkflowStep,
} from "@enzo/sdk";

/**
 * What a command shows, as a card under its own echo: plain text, text marked as an error, or
 * two columns (a wrapped description stays under its own column, #36). `null` shows nothing.
 */
export type ErrorReply = { text: string; error: true };
export type Reply = string | { text: string; error: true } | { rows: [string, string][] } | null;

/** The pickers a command can open instead of asking for an argument. */
export type PickerKind =
  | "login"
  | "logout"
  | "model"
  | "chats"
  | "delete"
  | "erase"
  | "emptytrash"
  | "memory"
  | "forget"
  | "reminders"
  | "cancel"
  | "rules"
  | "lift"
  | "helpers"
  | "stophelper"
  | "running"
  | "watches"
  | "enable"
  | "runs"
  | "stoprun"
  | "steps"
  | "library"
  | "libitem"
  | "libremove"
  | "playbookdelete"
  | "feed"
  | "ideas"
  | "idea"
  | "connector"
  | "fork"
  | "found"
  | "import";

export interface CommandContext {
  client: ChatClient &
    ApprovalsClient &
    PlaybooksClient &
    AboutClient &
    ConnectorsClient &
    ConnectorToolsClient &
    ImportClient &
    AccountsClient &
    MemoryClient &
    ScheduleClient &
    GoalsClient &
    MediaClient &
    PeopleClient &
    PrivacyClient &
    ProjectsClient &
    HelpersClient &
    WorkflowsClient &
    LibraryClient &
    FeedClient &
    ChatsClient &
    TrashClient &
    IdeasClient &
    SpendingClient &
    ContextClient &
    QuietClient &
    LoginsClient &
    PersonaClient;
  /** The conversation's current choice: a model, a tier, or null for smart routing. */
  current: string | null;
  /** This chat's id; null while it is fresh (created by its first message). */
  chatId: string | null;
  chooseBrain(choice: string | null): Promise<void>;
  /** Start a new conversation; the current one stays saved. A `temporary` one is not
   * remembered (ADR 0065). */
  newChat(options?: { temporary?: boolean }): Promise<void>;
  /** This chat is temporary (ADR 0065). */
  temporary: boolean;
  /** Make this temporary chat an ordinary one. */
  keepChat(): Promise<Reply>;
  /** The persona changed (ADR 0081): the header shows the new name. */
  personaChanged(persona: Persona): void;
  /** Open the hidden key prompt for a provider. */
  startLogin(provider: string): void;
  /** Read a secret at a hidden prompt (a passphrase, a password) and hand it to `submit` once;
   * it is never shown, kept in state or put in the chat. `submit`'s words show on the card. */
  askSecret(what: string, submit: (secret: string) => Promise<string | ErrorReply>): void;
  /** Sign in with ChatGPT in the browser. Shows progress itself; resolves with the outcome. */
  signInWithChatGPT(newAccount: boolean): Promise<Reply>;
  /** Sign in with Google (Gmail, Calendar) in the browser; asks for the user's own OAuth client
   * file first when none is set up. Shows progress itself; resolves with the outcome. */
  signInWithGoogle(access: GoogleAccess): Promise<Reply>;
  /** Sign in with Tavily in the browser: more web searches. */
  signInWithTavily(): Promise<Reply>;
  /** Ask for the user's own Google client at the hidden prompt, then sign in with it. */
  ownGoogleSetup(): Reply;
  /** Sign in with GitHub in the browser. Shows the link itself, or the code to type. */
  signInWithGitHub(code?: boolean): Promise<Reply>;
  /** Open a picker (Up/Down and Enter) instead of typing the argument. */
  pick(kind: PickerKind): void;
  /** Copy the last reply, or its last code block, to the clipboard. */
  copy(what: "reply" | "code"): Promise<Reply>;
  toggleSidebar(): void;
  /** Show or hide times, tokens and cost under each message; null switches it (#49). */
  setDetails(on: boolean | null): boolean;
  /** Send the last message that did not go through again. False: there is none. */
  resend(): Promise<boolean>;
  /** Open the guided setup (ADR 0048) over the chat. */
  openSetup(): Promise<Reply>;
  /** Accounts changed (connected, disconnected): reload what depends on them. */
  accountsChanged(): void;
  /** Reopen a past chat (#38). */
  openChat(conversationId: string): Promise<void>;
  /** Rename this chat, or say why it can't be yet. */
  renameChat(title: string): Promise<Reply>;
  /** Move this chat to the trash (after the user confirmed) and start a fresh one. */
  deleteChat(): Promise<Reply>;
  /** Ask before deleting one trashed chat forever, or the whole trash (``chat`` null). */
  askErase(chat: { id: string; title: string | null } | null, count: number): Reply;
  /** Delete for good what the user just confirmed; null: nothing was being asked about. */
  eraseConfirmed(): Promise<Reply>;
  /** The user kept it in the trash. */
  keepTrashed(): void;
  /** The list of memories to forget one from, or why there is none. */
  pickMemory(): Promise<Reply>;
  /** Ask before forgetting this memory. */
  askForget(id: number): Promise<Reply>;
  /** Forget the memory the user just confirmed; null: none was being asked about. */
  forgetMemory(): Promise<Reply>;
  /** The user kept the memory. */
  keepMemory(): void;
  /** The list of reminders to cancel one from, or why there is none. */
  pickReminder(): Promise<Reply>;
  /** Ask before cancelling this reminder. */
  askCancel(id: number): Promise<Reply>;
  /** Cancel the reminder the user just confirmed; null: none was being asked about. */
  cancelReminder(): Promise<Reply>;
  /** The user kept the reminder. */
  keepReminder(): void;
  /** The privacy rules to lift one from, or why there is none. */
  pickRule(): Promise<Reply>;
  /** Ask before lifting this rule. */
  askLift(id: number): Promise<Reply>;
  /** Lift the rule the user just confirmed; null: none was being asked about. */
  liftRule(): Promise<Reply>;
  /** The user kept the rule. */
  keepRule(): void;
  /** The helpers to open (all) or stop (those at work), or why there is none. */
  pickHelper(stop: boolean): Promise<Reply>;
  /** Helpers and runs at work and the next scheduled items, to stop or cancel one. */
  pickRunning(): Promise<Reply>;
  /** Ask before cancelling this watch. */
  askCancelWatch(id: number): Promise<Reply>;
  /** The watches that are off or stopped, to turn one on, or why there is none. */
  pickWatch(): Promise<Reply>;
  /** Read this watch now and ask before turning it on (spec §9.4: a dry run first). */
  askEnable(id: number): Promise<Reply>;
  /** Turn on the watch the user just confirmed, from the check they saw; null: none asked. */
  enableWatch(): Promise<Reply>;
  /** The user kept the watch off. */
  keepWatchOff(): void;
  /** Start a workflow with its inputs on one line; a fresh chat opens the run's own chat. */
  startWorkflow(name: string, text: string): Promise<Reply>;
  /** The workflow runs to see (all) or stop (those at work), or why there is none. */
  pickRun(stopping: boolean): Promise<Reply>;
  /** One run's steps, each with how it went and its agent: Enter opens a step's chat. */
  pickStep(run: number): Promise<Reply>;
  /** The Library, or the items with these words, to pick one from; or why there is none. */
  pickLibrary(words: string): Promise<Reply>;
  /** What Enzo did on its own, newest first, to open one's chat; or that there is nothing. */
  pickFeed(): Promise<Reply>;
  /** Check a server the user is adding (asking for its key first, hidden, when it needs one),
   * show its tools and ask whether to add it. */
  addConnector(spec: ConnectorSpec, needsKey: boolean): Promise<Reply>;
  /** Sign in to a saved server again (ADR 0098): the link, the wait, then its state. */
  signInAgainConnector(name: string): Promise<Reply>;
  /** Add the server the user just confirmed; null: none was being asked about. */
  confirmConnector(): Promise<Reply>;
  /** The user did not add it: nothing is saved. */
  dropConnector(): Reply;
  /** Read another assistant's answer into rows and ask which to save (ADR 0064). */
  readImport(source: string, paste: string): Promise<Reply>;
  /** Tick or untick rows of the import being asked about. */
  tickImport(rows: number[], on: boolean): Reply;
  /** Save the ticked rows; null: no import was being asked about. */
  saveImport(): Promise<Reply>;
  /** The user saved nothing. */
  dropImport(): Reply;
  /** The open ideas to pick one from, or that there is none (ADR 0059). */
  pickIdeas(): Promise<Reply>;
  /** /fork: the user's messages in this chat, to pick where the copy ends (EZ-13). */
  pickFork(): Promise<Reply>;
  /** The chats that mention these words or mean them (EZ-10), to open one; or why none. */
  searchChats(words: string): Promise<Reply>;
  /** Copy this chat's first `turns` turns into a new chat and open it. */
  forkChat(turns: number): Promise<Reply>;
  /** /export: this chat as Markdown in ~/Enzo/Exports, kept in the Library (EZ-03). */
  exportChat(): Promise<Reply>;
  /** What can be done with this idea: start it, dismiss it, keep it. */
  ideaItem(id: number): Promise<Reply>;
  /** A new chat with the idea in the message box, to read and send. */
  startIdea(id: number): Promise<Reply>;
  /** What can be done with this item: open, save a copy, remove. */
  libraryItem(id: number): Promise<Reply>;
  /** Open a copy of it in the computer's own app. */
  openLibraryItem(id: number): Promise<Reply>;
  /** Save a copy of it in Downloads. */
  saveLibraryItem(id: number): Promise<Reply>;
  /** Ask before moving it to the trash. */
  askRemoveLibrary(id: number): Promise<Reply>;
  /** Move the item the user just confirmed to the trash; null: none was being asked about. */
  removeLibraryItem(): Promise<Reply>;
  /** The user kept it. */
  keepLibraryItem(): void;
  /** Ask before deleting the user's own playbook. */
  askDeletePlaybook(name: string): Promise<Reply>;
  /** Delete the playbook the user just confirmed; null: none was being asked about. */
  deletePlaybook(): Promise<Reply>;
  /** The user kept it. */
  keepPlaybook(): void;
  /** Install the newer Enzo and restart on it, or with `later` hide the line until the next
   * start (ADR 0054). Shows progress itself. */
  updateEnzo(later: boolean): Promise<Reply>;
  quit(): void;
}

interface Command {
  usage: string;
  summary: string;
  /** Exactly this many arguments; anything else shows the usage (and never echoes the input). */
  args: 0 | 1;
  /** With `args: 1`, no argument is fine too: the command opens a picker. */
  optional?: true;
  /** Extra arguments allowed exactly as written, e.g. `/login chatgpt new`. */
  also?: readonly string[];
  /** Shown instead of the usage when there are too many arguments. */
  tooMany?: string;
  /** Not listed in /help or the popup (another name for a listed command). */
  hidden?: true;
  /** With `args: 1`, the rest of the line is the argument (a name with spaces). */
  rest?: true;
  /** With `rest`, that text exactly as typed (spaces inside quotes kept), not re-joined words. */
  exact?: true;
  /** The command card's title shows only this many words after the name (a paste stays off it). */
  echoWords?: number;
  run(ctx: CommandContext, arg: string): Reply | Promise<Reply>;
}

const error = (text: string): Reply => ({ text, error: true });

const quit: Command = {
  usage: "/quit",
  summary: "exit Enzo (or type exit, or press ctrl+d)",
  args: 0,
  run(ctx) {
    ctx.quit();
    return null;
  },
};

const scheduledCommand: Command = {
  usage: "/scheduled",
  summary: "your reminders, scheduled tasks and watches (also /reminders, /tasks)",
  args: 0,
  async run(ctx) {
    const [all, watches] = await Promise.all([ctx.client.scheduled(), ctx.client.watches()]);
    return scheduledReply(all, watches);
  },
};

const watchesCommand: Command = {
  usage: "/watches",
  summary: "what Enzo watches for a change, and what each last read (also /hooks)",
  args: 0,
  async run(ctx) {
    return watchesReply(await ctx.client.watches());
  },
};

const chats: Command = {
  usage: "/chats [words]",
  summary: "your past chats: reopen one, or find one by what was said (also /resume, ctrl+r)",
  args: 1,
  optional: true,
  rest: true,
  run(ctx, words) {
    if (words) return ctx.searchChats(words);
    ctx.pick("chats");
    return null;
  },
};

const trash: Command = {
  usage: "/trash [restore <number> | delete <number> | empty]",
  summary: "chats you deleted: list them, bring one back, or delete for good (asks first)",
  args: 1,
  optional: true,
  rest: true,
  also: ["keep", "confirm"],
  async run(ctx, arg) {
    const words = arg.split(/\s+/).filter(Boolean);
    if (words.length === 1 && words[0] === "keep") {
      ctx.keepTrashed();
      return null;
    }
    if (words.length === 1 && words[0] === "confirm") return ctx.eraseConfirmed();
    const listed = await ctx.client.trashedConversations();
    if (words.length === 0) return trashReply(listed);
    const [verb, n] = words;
    if (verb === "empty" && words.length === 1) {
      if (listed.length === 0) return "The trash is empty.";
      return ctx.askErase(null, listed.length);
    }
    const at = Number(n);
    const known = verb === "restore" || verb === "delete";
    if (!known || words.length !== 2 || !Number.isInteger(at) || at < 1)
      return error(`Usage: ${trash.usage}`);
    const chat = listed[at - 1];
    if (!chat) return error(`There is no chat ${at} in the trash: see /trash.`);
    if (verb === "delete") return ctx.askErase(chat, 1);
    await ctx.client.restoreConversation(chat.id);
    return `Brought back “${chat.title ?? "Untitled chat"}”: it's in /chats again.`;
  },
};

/** The trash as a numbered list, most recently deleted first. */
export function trashReply(chats: readonly { title: string | null }[]): Reply {
  if (chats.length === 0) return "The trash is empty.";
  const lines = chats.map((c, i) => `  ${i + 1}. ${c.title ?? "Untitled chat"}`);
  return [
    "Chats you deleted, newest first:",
    ...lines,
    "Bring one back with /trash restore <number>.",
    "Delete one for good with /trash delete <number>, or all of them with /trash empty.",
    "Deleting for good also removes the helpers and workflow runs that chat started.",
    "What Enzo made from a chat stays (memories, goals, tasks, Library files), as do backups.",
  ].join("\n");
}

/** Who ends a sign-in, and where the user can end it by hand when that was not confirmed. */
const SIGN_INS: Record<string, { name: string; by: string; ended: string; manual: string }> = {
  chatgpt: {
    name: "ChatGPT",
    by: "OpenAI",
    ended: "OpenAI ended the session",
    manual: `To end it there, disconnect Enzo in ChatGPT Settings → Usage:\n${CHATGPT_USAGE_URL}`,
  },
  google: {
    name: "Google",
    by: "Google",
    ended: "Google removed Enzo's access to Gmail and Calendar",
    manual: `To be sure, remove Enzo in your Google Account:\n${GOOGLE_PERMISSIONS_URL}`,
  },
  github: {
    name: "GitHub",
    by: "GitHub",
    ended: "GitHub removed Enzo's access",
    manual: `${GITHUB_MANUAL}\n${GITHUB_APPLICATIONS_URL}`,
  },
  tavily: {
    name: "Tavily",
    by: "Tavily",
    ended: "Tavily ended Enzo's access",
    manual: `${TAVILY_MANUAL}\n${TAVILY_ACCOUNT_URL}`,
  },
};

/** Exactly what disconnecting did (#47): a key deleted here, or a sign-in ended (or not) there. */
export function signedOut(provider: string, out: Disconnected): Reply {
  if (out.method === null) return `Already signed out: ${provider} is not connected.`;
  const signIn = SIGN_INS[out.method];
  if (!signIn) return `Disconnected ${provider}. Its API key was deleted from this computer.`;
  const who = out.label ? ` (${out.label})` : "";
  if (out.remote_sign_out === "confirmed")
    return `Signed out of ${signIn.name}${who}. ${signIn.ended}.`;
  if (out.remote_sign_out === "already_ended") {
    return `Signed out of ${signIn.name}${who}. ${signIn.by} said that sign-in had already ended.`;
  }
  const why =
    out.remote_failure === "unavailable"
      ? `${signIn.by} could not be reached`
      : out.remote_failure === "refused"
        ? `${signIn.by} refused the request`
        : `Enzo had no way to ask ${signIn.by}`;
  return error(
    `Signed out of ${signIn.name}${who} on this computer, but ${signIn.by} did not confirm the sign-in ended (${why}). ${signIn.manual}`,
  );
}

export const COMMANDS: Record<string, Command> = {
  "/login": {
    usage: "/login [provider|chatgpt]",
    summary: "your ChatGPT plan, Google, or a key (hidden)",
    args: 1,
    optional: true,
    also: [
      "chatgpt new",
      "google read",
      "google own",
      "google enzo",
      "github code",
      "github token",
      "tavily key",
    ],
    // A key typed on the command line is on screen and may land in history: refuse it.
    tooMany:
      "Never type a key on the command line. Run /login <provider> and paste it at the hidden prompt.",
    async run(ctx, provider) {
      if (!provider) {
        ctx.pick("login");
        return null;
      }
      if (provider === "chatgpt" || provider === "chatgpt new") {
        return ctx.signInWithChatGPT(provider === "chatgpt new");
      }
      if (provider === "google" || provider === "google read") {
        return ctx.signInWithGoogle(provider === "google read" ? "read" : "full");
      }
      if (provider === "google own") return ctx.ownGoogleSetup();
      if (provider === "google enzo") {
        // Back to the sign-in Enzo ships (ADR 0112): the user's own client is forgotten first.
        await ctx.client.forgetGoogleClient();
        return ctx.signInWithGoogle("full");
      }
      const connections = await ctx.client.connections();
      if (provider === "github" || provider === "github code" || provider === "github token") {
        const github = connections.find((c) => c.provider === "github");
        if (!github) {
          return error(
            `Unknown provider: github. Providers: ${connections.map((c) => c.provider).join(", ")}`,
          );
        }
        if (provider !== "github token" && github.methods.includes("github")) {
          return ctx.signInWithGitHub(provider === "github code");
        }
        ctx.startLogin("github");
        const oauth = github.methods.includes("github")
          ? " (or sign in in your browser instead: /login github)"
          : "";
        return `Connecting github. Paste your personal access token below; it is never shown or saved in chats.${oauth}`;
      }
      const known = connections.map((c) => c.provider);
      if (provider === "tavily" || provider === "tavily key") {
        const tavily = connections.find((c) => c.provider === "tavily");
        const signIn = tavily?.methods.includes("tavily") ?? false;
        if (provider === "tavily" && signIn) return ctx.signInWithTavily();
        if (tavily) {
          ctx.startLogin("tavily");
          const browser = signIn ? " (or sign in in your browser instead: /login tavily)" : "";
          return `Connecting tavily. Paste your API key below; it is never shown or saved in chats.${browser}`;
        }
      }
      if (!known.includes(provider)) {
        return error(`Unknown provider: ${provider}. Providers: ${known.join(", ")}`);
      }
      ctx.startLogin(provider);
      const plan =
        provider === "openai" ? " (or use your ChatGPT plan instead: /login chatgpt)" : "";
      const help = keyHelp(provider);
      const get = help ? `\n${help.why ? `${help.why} ` : ""}Get one at:\n${help.page}` : "";
      return `Connecting ${provider}. Paste your API key below; it is never shown or saved in chats.${plan}${get}`;
    },
  },
  "/logout": {
    usage: "/logout [provider]",
    summary: "disconnect: delete a key or sign out of ChatGPT",
    args: 1,
    optional: true,
    async run(ctx, provider) {
      if (!provider) {
        // An empty picker only says "Nothing matches": say why instead.
        if (!(await ctx.client.connections()).some((c) => c.connected)) {
          return "No account is connected, so there is nothing to disconnect.";
        }
        ctx.pick("logout");
        return null;
      }
      const out = await ctx.client.disconnect(provider);
      ctx.accountsChanged();
      return signedOut(provider, out);
    },
  },
  "/setup": {
    usage: "/setup",
    summary: "the guided setup: model account, search, Google, GitHub",
    args: 0,
    run: (ctx) => ctx.openSetup(),
  },
  "/connections": {
    usage: "/connections",
    summary: "providers, connection state and models",
    args: 0,
    async run(ctx) {
      return (await ctx.client.connections()).map(describeConnection).join("\n");
    },
  },
  "/check": {
    usage: "/check <provider>",
    summary: "test a saved key or sign-in",
    args: 1,
    async run(ctx, provider) {
      const r = await ctx.client.checkConnection(provider);
      if (!r.ok) return error(`${provider}: ${r.detail}`);
      return `${provider}: ${r.detail ?? "the connection works."}`;
    },
  },
  "/models": {
    usage: "/models",
    summary: "models by tier: fast, balanced, powerful",
    args: 0,
    async run(ctx) {
      return describeCatalog(await ctx.client.brains(), ctx.current);
    },
  },
  "/model": {
    usage: "/model [name|tier|auto]",
    summary: "pick a model, a tier, or auto (smart routing)",
    args: 1,
    optional: true,
    async run(ctx, arg) {
      if (!arg) {
        ctx.pick("model");
        return null;
      }
      const brains = await ctx.client.brains();
      const picked = resolveChoice(arg, brains);
      if ("error" in picked) return error(picked.error);
      await ctx.chooseBrain(picked.choice);
      return `Model: ${describeChoice(picked.choice, brains)}`;
    },
  },
  "/new": {
    usage: "/new",
    summary: "start a new chat (this one stays saved)",
    args: 0,
    async run(ctx) {
      await ctx.newChat();
      return null; // the opening screen says it: a fresh chat
    },
  },
  "/temp": {
    usage: "/temp",
    summary: "start a temporary chat: Enzo won't remember it, and deletes it after 7 days",
    args: 0,
    async run(ctx) {
      await ctx.newChat({ temporary: true });
      return null; // the sign above the input says it, for as long as the chat is open
    },
  },
  "/keep": {
    usage: "/keep",
    summary: "keep this temporary chat: an ordinary chat from now on",
    args: 0,
    run(ctx) {
      if (!ctx.temporary) return "This chat is already kept: only a /temp chat needs /keep.";
      return ctx.keepChat();
    },
  },
  "/retry": {
    usage: "/retry",
    summary: "send your last message again if it failed",
    args: 0,
    async run(ctx) {
      return (await ctx.resend()) ? null : "Nothing to send again: your last message went through.";
    },
  },
  "/copy": {
    usage: "/copy [code]",
    summary: "copy the last reply (or its last code block)",
    args: 0,
    also: ["code"],
    run: (ctx, what) => ctx.copy(what === "code" ? "code" : "reply"),
  },
  "/details": {
    usage: "/details [on|off]",
    summary: "show or hide times, tokens and cost",
    args: 0,
    also: ["on", "off"],
    run(ctx, arg) {
      const on = ctx.setDetails(arg === "on" ? true : arg === "off" ? false : null);
      return on
        ? "Details on: each message shows when it was sent, its model, time, tokens and cost."
        : "Details off. The status bar still shows what this chat used.";
    },
  },
  "/sidebar": {
    usage: "/sidebar",
    summary: "show or hide the side panel",
    args: 0,
    run(ctx) {
      ctx.toggleSidebar();
      return null;
    },
  },
  "/chats": chats,
  "/trash": trash,
  "/resume": { ...chats, usage: "/resume [words]", hidden: true },
  "/open": {
    usage: "/open <chat>",
    summary: "reopen a chat (the /chats list uses it)",
    args: 1,
    hidden: true,
    async run(ctx, id) {
      await ctx.openChat(id);
      return null;
    },
  },
  "/rename": {
    usage: "/rename <name>",
    summary: "give this chat a name",
    args: 1,
    rest: true,
    run: (ctx, title) => ctx.renameChat(title),
  },
  "/delete": {
    usage: "/delete",
    summary: "move this chat to the trash (asks first)",
    args: 0,
    also: ["confirm", "keep"],
    async run(ctx, answer) {
      if (answer === "confirm") return ctx.deleteChat();
      if (answer === "keep") return null;
      if (!ctx.chatId) return "Nothing to delete: this chat has no messages yet.";
      ctx.pick("delete");
      return null;
    },
  },
  "/memory": {
    usage: "/memory [import | sensitive [on|off] | quiet <n> | unquiet <n> | always <n> [off]]",
    summary:
      "what Enzo remembers about you (import: bring it over from ChatGPT, Claude or Gemini; sensitive: keep health, beliefs and the like out; quiet: keep one but never bring it up; always: keep one in mind in every chat)",
    args: 1,
    optional: true,
    rest: true,
    exact: true,
    echoWords: 2, // "/memory import ChatGPT", never the pasted answer
    async run(ctx, arg) {
      if (!arg) return memoryReply(await ctx.client.memories());
      const sensitive = /^sensitive(?:\s+(on|off))?$/.exec(arg);
      if (sensitive) {
        const [, choice] = sensitive;
        // Typing it is the user's own yes (ADR 0089): the brain cannot turn it on or off.
        const state = choice
          ? await ctx.client.setSensitiveTopics(choice === "on")
          : await ctx.client.sensitiveTopics();
        return state.words;
      }
      const quiet = /^(quiet|unquiet)(?:\s+(\S+))?$/.exec(arg);
      if (quiet) {
        const [, verb, number] = quiet;
        if (!number || !/^\d+$/.test(number) || Number(number) < 1) {
          return error("Usage: /memory quiet <number> or /memory unquiet <number>");
        }
        // Typing it is the user's own choice (ADR 0094): the brain cannot make one quiet or loud.
        await ctx.client.setMemoryQuiet(Number(number), verb === "quiet");
        return verb === "quiet"
          ? `Memory #${number} is quiet: Enzo keeps it but will not bring it up. /memory unquiet ${number} undoes it.`
          : `Memory #${number} is not quiet: Enzo may bring it up again.`;
      }
      const always = /^always(?:\s+(\S+))?(?:\s+(\S+))?$/.exec(arg);
      if (always) {
        const [, number, off] = always;
        if (!number || !/^\d+$/.test(number) || Number(number) < 1 || (off && off !== "off")) {
          return error("Usage: /memory always <number>, or /memory always <number> off");
        }
        // The user's own choice (ADR 0121): Enzo can add one itself, never take one off.
        await ctx.client.setMemoryAlways(Number(number), !off);
        return off
          ? `Memory #${number} now comes along only when you talk about it. /memory always ${number} undoes it.`
          : `Enzo keeps memory #${number} in mind in every chat. /memory always ${number} off undoes it.`;
      }
      const found = /^import(?:\s+(\S+)(?:\s+([\s\S]*))?)?$/.exec(arg);
      if (!found) return error(`Usage: ${COMMANDS["/memory"]?.usage}`);
      const [, word = "", rest = ""] = found;
      if (!word) return importHow(await ctx.client.importPrompt());
      if (word === "confirm" && !rest) return ctx.saveImport();
      if (word === "cancel" && !rest) return ctx.dropImport();
      if (word === "tick" || word === "untick") {
        const rows = rest
          .split(/[\s,]+/)
          .filter(Boolean)
          .map(Number);
        if (rows.length === 0 || rows.some((n) => !Number.isInteger(n) || n < 1)) {
          return error(`Usage: /memory import ${word} <row numbers>, e.g. 2 5`);
        }
        return ctx.tickImport(rows, word === "tick");
      }
      if (!rest.trim()) {
        return error(`Paste the answer after the name: /memory import ${word} <paste here>`);
      }
      return ctx.readImport(word, rest.trim());
    },
  },
  "/forget": {
    usage: "/forget",
    summary: "remove something Enzo remembers (asks first)",
    args: 1,
    optional: true,
    also: ["keep", "confirm"],
    async run(ctx, arg) {
      if (arg === "keep") {
        ctx.keepMemory();
        return null;
      }
      if (arg === "confirm") return ctx.forgetMemory();
      if (!arg) return ctx.pickMemory();
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /forget");
      return ctx.askForget(id);
    },
  },
  "/privacy": {
    usage: "/privacy [lift]",
    summary: "what Enzo never shares with others (lift: remove a rule, asks first)",
    args: 1,
    optional: true,
    also: ["lift", "keep", "confirm"],
    async run(ctx, arg) {
      if (arg === "keep") {
        ctx.keepRule();
        return null;
      }
      if (arg === "confirm") return ctx.liftRule();
      if (arg === "lift") return ctx.pickRule();
      if (!arg) return privacyReply(await ctx.client.privacyRules(ctx.chatId));
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /privacy [lift]");
      return ctx.askLift(id);
    },
  },
  "/approvals": {
    usage: "/approvals [revoke <number> | revoke all]",
    summary: "what you approved for this session in this chat (revoke: ask again)",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const id = ctx.chatId;
      if (!id) return "Nothing is approved for this session in this chat yet.";
      const all = await ctx.client.sessionApprovals(id);
      const [verb = "", which = "", ...more] = arg.trim().split(/\s+/);
      if (!verb) return approvalsReply(all);
      if (verb !== "revoke" || !which || more.length) {
        return error("Usage: /approvals [revoke <number> | revoke all]");
      }
      const chosen = which === "all" ? all : [all[Number(which) - 1]];
      if (chosen.length === 0 || chosen.some((g) => !g)) {
        return error(`There is no session approval ${which}. /approvals lists them.`);
      }
      for (const g of chosen) if (g) await ctx.client.revokeSessionApproval(id, g.id);
      const words = chosen.map((g) => g?.words).join("; ");
      return `Enzo asks again for: ${words}`;
    },
  },
  "/about": {
    usage: "/about [edit]",
    summary: "what Enzo should always keep in mind about you and how you like answers",
    args: 1,
    optional: true,
    async run(ctx, arg) {
      const verb = arg.trim();
      if (verb && verb !== "edit") return error("Usage: /about [edit]");
      if (verb === "edit") {
        const opened = await ctx.client.openAbout();
        return opened.opened
          ? `Opened in your editor:\n${opened.location}\nEnzo follows it from your next message.`
          : `Edit it in any text editor:\n${opened.location}\nEnzo follows it from your next message.`;
      }
      return aboutReply(await ctx.client.about());
    },
  },
  "/persona": {
    usage: "/persona [friend | aide | playful | plain | own | name <name> | edit]",
    summary: "Enzo's character and the name you call it",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [verb = "", ...more] = arg.trim().split(/\s+/);
      const now = await ctx.client.persona();
      if (!verb) return personaReply(now);
      if (verb === "edit" && !more.length) {
        const opened = await ctx.client.openPersona();
        const where = opened.opened ? "Opened in your editor" : "Edit it in any text editor";
        return `${where}:\n${opened.location}\nThen pick it with /persona own.`;
      }
      if (verb === "name") {
        const chosen = await ctx.client.choosePersona({ name: more.join(" ") });
        ctx.personaChanged(chosen);
        return chosen.name === DEFAULT_NAME
          ? "Back to Enzo, from your next message."
          : `From your next message, Enzo goes by ${chosen.name}.`;
      }
      const preset = now.presets.find((p) => p.id === verb);
      if (!preset || more.length) {
        return error(
          "Usage: /persona [friend | aide | playful | plain | own | name <name> | edit]",
        );
      }
      const chosen = await ctx.client.choosePersona({ preset: preset.id });
      ctx.personaChanged(chosen);
      return `${preset.label}: ${preset.blurb} From your next message.`;
    },
  },
  "/playbooks": {
    usage: "/playbooks [show <name> | edit <name> | delete <name>]",
    summary: "the steps Enzo follows for kinds of tasks: yours and the built-in ones",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [verb = "", name = "", ...more] = arg.trim().split(/\s+/);
      if (!verb) return playbooksReply(await ctx.client.playbooks());
      if (verb === "delete" && name === "keep" && !more.length) {
        ctx.keepPlaybook();
        return null;
      }
      if (verb === "delete" && name === "confirm" && !more.length) return ctx.deletePlaybook();
      if (!["show", "edit", "delete"].includes(verb) || !name || more.length) {
        return error("Usage: /playbooks [show <name> | edit <name> | delete <name>]");
      }
      if (verb === "delete") return ctx.askDeletePlaybook(name);
      if (verb === "show") {
        const p = await ctx.client.playbook(name);
        const where = p.location ? `Yours, in ${p.location}` : "Built in (read-only)";
        return `${p.title ?? p.name} · ${where}\n\n${p.text.trimEnd()}`;
      }
      const opened = await ctx.client.openPlaybook(name);
      return opened.opened
        ? `Opened in your editor:\n${opened.location}\nEnzo follows your changes from your next message.`
        : `Edit it in any text editor:\n${opened.location}\nEnzo follows your changes from your next message.`;
    },
  },
  "/projects": {
    usage: "/projects [add <folder> | remove <number>]",
    summary: "code folders Enzo may work in (add one, or remove one)",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [verb = "", ...rest] = arg.trim().split(/\s+/);
      const what = arg.trim().slice(verb.length).trim();
      if (!verb) return projectsReply(await ctx.client.projects());
      if (verb === "add" && what) {
        const p = await ctx.client.grantProject(what);
        return `Enzo may now work in ${p.folder} (#${p.id}). Every change, command and commit still asks you first.`;
      }
      if (verb === "remove" && rest.length === 1) {
        const p = await ctx.client.revokeProject(what);
        return `Enzo no longer works in ${p.folder}.`;
      }
      return error("Usage: /projects [add <folder> | remove <number>]");
    },
  },
  "/goals": {
    usage: "/goals [done]",
    summary: "what you are working toward (done: the finished ones)",
    args: 0,
    also: ["done"],
    async run(ctx, which) {
      const done = which === "done";
      return goalsReply(await ctx.client.goals(done ? "closed" : "open"), done);
    },
  },
  "/context": {
    usage: "/context",
    summary: "how full this chat is, part by part, before older messages are summarized",
    args: 0,
    async run(ctx) {
      if (!ctx.chatId) return "Nothing yet: this chat starts with your first message.";
      const use = await ctx.client.context(ctx.chatId);
      if (!use) return "No model account is connected yet: /login connects one.";
      return contextReply(use);
    },
  },
  "/quiet": {
    usage:
      "/quiet [22:00-07:30 | days sat,sun | weekends | days none | feed-only <kind> | notify <kind> | off]",
    summary:
      "hours and days when Enzo's own reports make no notification (reminders still do), and kinds of report that never do",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const reply = await quietCommand(ctx.client, arg ?? "");
      return reply.error ? error(reply.text) : reply.text;
    },
  },
  "/logins": {
    usage: "/logins [unlock | lock | add <site> <username> | delete <n>]",
    summary: "logins Enzo can fill into a site's sign-in form, after you approve each use",
    args: 1,
    optional: true,
    rest: true,
    // The passphrase and the password are only ever read at the hidden prompt.
    async run(ctx, arg) {
      const [word, site, username, ...extra] = (arg ?? "").split(/\s+/).filter(Boolean);
      const usage =
        "Usage: /logins, /logins unlock, /logins lock, /logins add <site> <username>, or /logins delete <n>";
      try {
        if (!word) return loginsWords(await ctx.client.logins());
        if (word === "lock" && site === undefined) {
          await ctx.client.loginsLock();
          return "The login vault is locked.";
        }
        if (word === "unlock" && site === undefined) {
          const vault = await ctx.client.logins();
          const first = !vault.set_up;
          ctx.askSecret(
            first ? `new vault passphrase (${MIN_PASSPHRASE}+ characters)` : "vault passphrase",
            async (secret) => {
              try {
                await (first ? ctx.client.loginsSetup(secret) : ctx.client.loginsUnlock(secret));
                return first
                  ? "The login vault is set up and unlocked. There is no way to recover the passphrase."
                  : "The login vault is unlocked. It locks again after 15 idle minutes.";
              } catch (e) {
                return { text: reasonOf(e), error: true };
              }
            },
          );
          return first
            ? "Choose a passphrase for a new login vault. It is never shown or saved."
            : "Type the vault passphrase below. It is never shown or saved.";
        }
        if (word === "add" && site !== undefined && username !== undefined && extra.length === 0) {
          ctx.askSecret(`password for ${username} on ${site}`, async (secret) => {
            try {
              const saved = await ctx.client.loginAdd(site, username, secret);
              return `Saved the login for ${saved.username} on ${saved.site}. Enzo never sees the password.`;
            } catch (e) {
              return { text: reasonOf(e), error: true };
            }
          });
          return `Type the password for ${username} on ${site} below. It is never shown or saved in chats.`;
        }
        if (word === "delete" && site !== undefined && username === undefined) {
          const found = (await ctx.client.logins()).logins[Number(site) - 1];
          if (!found) return error(`There is no login number ${site}. /logins lists them.`);
          await ctx.client.loginDelete(found.id);
          return `Forgot the login for ${found.username} on ${found.site}.`;
        }
        return error(usage);
      } catch (e) {
        return error(reasonOf(e));
      }
    },
  },
  "/phone": {
    usage: "/phone [on [server] | off | test]",
    summary:
      "pings on your phone through ntfy, with no content: Enzo has a reminder, an approval is waiting",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [word, server, ...extra] = (arg ?? "").split(/\s+/).filter(Boolean);
      const usage = "Usage: /phone, /phone on [your ntfy server], /phone off, or /phone test";
      if (!word) return phoneWords(await ctx.client.phone());
      if (extra.length > 0 || (server !== undefined && word !== "on")) return error(usage);
      if (word === "off") {
        await ctx.client.phoneOff();
        return "Phone pings are off: the topic is forgotten. Remove it from the ntfy app too.";
      }
      if (word === "test") {
        try {
          const sent = await ctx.client.phoneTest();
          return sent
            ? "Test ping sent: it should show on your phone now."
            : error("The test ping did not go out: check the ntfy server, then try again.");
        } catch (e) {
          return error(reasonOf(e));
        }
      }
      if (word !== "on") return error(usage);
      try {
        return phoneWords(await ctx.client.phoneOn(server));
      } catch (e) {
        return error(reasonOf(e));
      }
    },
  },
  "/usage": {
    usage: "/usage [limit <dollars>|off]",
    summary: "what Enzo spent on models, and the daily limit where it pauses and asks",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [word, amount, ...extra] = (arg ?? "").split(/\s+/).filter(Boolean);
      if (word) {
        const to = word === "limit" && !extra.length ? typedLimit(amount ?? "") : undefined;
        if (to === undefined)
          return error("Usage: /usage limit <dollars> (0 to 1000), or /usage limit off");
        const set = await ctx.client.setDailyLimit?.(to);
        return set ? dailyLimitWords(set) : error("This Enzo has no daily limit yet.");
      }
      return spendingReply(await ctx.client.spending(localZone() ?? "UTC"));
    },
  },
  "/media": {
    usage: "/media [limit <dollars>|off]",
    summary: "what images and videos cost today, and the daily limit",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [word, amount, ...extra] = (arg ?? "").split(/\s+/).filter(Boolean);
      if (!word) return mediaReply(await ctx.client.media());
      if (extra.length > 0) return error("Usage: /media [limit <dollars>|off]");
      if (word !== "limit") return error("Usage: /media [limit <dollars>|off]");
      if (amount === "off")
        return mediaReply(await ctx.client.setMediaLimit(null), "Daily limit turned off.");
      const dollars = Number((amount ?? "").replace(/^\$/, ""));
      if (!amount || !Number.isFinite(dollars) || dollars < 0 || dollars > 1000) {
        return error("Usage: /media limit <dollars> (0 to 1000), or /media limit off");
      }
      const set = await ctx.client.setMediaLimit(dollars);
      return mediaReply(set, `Daily limit set to ${dollarWords(dollars)}.`);
    },
  },
  "/people": {
    usage: "/people [name]",
    summary: "the people in your life Enzo knows, and what it knows about one",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const list = await ctx.client.people();
      if (!arg) return peopleReply(list);
      const found = findPerson(list, arg);
      if (typeof found === "string") return error(found);
      return personReply(await ctx.client.person(found.id), list.file);
    },
  },
  "/tracked": {
    usage: "/tracked [done]",
    summary: "what you lent, borrowed, owe, are owed or wait for (done: settled ones)",
    args: 0,
    also: ["done"],
    async run(ctx, which) {
      const done = which === "done";
      return trackedReply(await ctx.client.tracked(done ? "closed" : "open"), done);
    },
  },
  "/brief": {
    usage: "/brief [drafts [on|off]]",
    summary:
      "your day now: calendar, unread email, what is due, goals, birthdays (drafts: reply drafts after it)",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      const [word, choice, ...extra] = (arg ?? "").split(/\s+/).filter(Boolean);
      if (word) {
        const usage = "Usage: /brief, /brief drafts, or /brief drafts on|off";
        if (word !== "drafts" || extra.length > 0) return error(usage);
        if (choice === undefined) return (await ctx.client.draftReplies()).words;
        if (choice !== "on" && choice !== "off") return error(usage);
        // Typing it is the user's own yes, like the card's in a chat (ADR 0082).
        return (await ctx.client.setDraftReplies(choice === "on")).words;
      }
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const now = await ctx.client.brief(zone);
      return `${now.text}\n\nTo get it every morning, tell Enzo, like “send me my brief at 7:30”.`;
    },
  },
  "/scheduled": scheduledCommand,
  "/reminders": { ...scheduledCommand, usage: "/reminders", hidden: true },
  "/tasks": { ...scheduledCommand, usage: "/tasks", hidden: true },
  "/watches": watchesCommand,
  "/hooks": { ...watchesCommand, usage: "/hooks", hidden: true },
  "/enable": {
    usage: "/enable [watch]",
    summary: "turn a watch on, after seeing what it reads now (asks first)",
    args: 1,
    optional: true,
    also: ["keep", "confirm"],
    async run(ctx, arg) {
      if (arg === "keep") {
        ctx.keepWatchOff();
        return "Left off.";
      }
      if (arg === "confirm") return ctx.enableWatch();
      if (!arg) return ctx.pickWatch();
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /enable [watch]");
      return ctx.askEnable(id);
    },
  },
  "/cancel": {
    usage: "/cancel",
    summary: "cancel a reminder, scheduled task or watch (asks first)",
    args: 1,
    optional: true,
    also: ["keep", "confirm"],
    async run(ctx, arg) {
      if (arg === "keep") {
        ctx.keepReminder();
        return null;
      }
      if (arg === "confirm") return ctx.cancelReminder();
      if (!arg) return ctx.pickReminder();
      if (/^w[1-9]\d*$/.test(arg)) return ctx.askCancelWatch(Number(arg.slice(1)));
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /cancel");
      return ctx.askCancel(id);
    },
  },
  "/helpers": {
    usage: "/helpers [stop]",
    summary: "long work Enzo handed to helpers: open one's chat, or stop one",
    args: 0,
    also: ["stop"],
    run: (ctx, arg) => ctx.pickHelper(arg === "stop"),
  },
  "/running": {
    usage: "/running",
    summary:
      "everything running now: helpers, workflow runs, what is scheduled next; pick one to stop",
    args: 0,
    run: (ctx) => ctx.pickRunning(),
  },
  "/update": {
    usage: "/update [later]",
    summary: "install the newer Enzo and restart on it (later: hide the line for now)",
    args: 1,
    optional: true,
    also: ["later"],
    run(ctx, arg) {
      if (arg && arg !== "later") return error("Usage: /update [later]");
      return ctx.updateEnzo(arg === "later");
    },
  },
  "/main": {
    usage: "/main",
    summary: "open your main chat: one long-running chat (made the first time)",
    args: 0,
    async run(ctx) {
      const id = await ctx.client.mainChat();
      await ctx.openChat(id);
      // A new main chat says what it is, instead of looking like any fresh chat.
      const [first] = await ctx.client.conversations(1);
      return first?.id === id && first.messages === 0
        ? "Your main chat: one long-running chat for everything. /main opens it from any chat."
        : null;
    },
  },
  "/pin": {
    usage: "/pin",
    summary: "make this chat your main chat",
    args: 0,
    async run(ctx) {
      if (!ctx.chatId) return "Send a message first: a new chat is saved with its first message.";
      await ctx.client.pinConversation(ctx.chatId);
      return "This is now your main chat: /main opens it from any chat.";
    },
  },
  "/connectors": {
    usage: "/connectors [add <name> … | check <name> | remove <name> | on|off <name> <tool>]",
    summary: "MCP servers you add yourself: list, add, check or remove one, or turn a tool off",
    args: 1,
    optional: true,
    rest: true,
    exact: true,
    async run(ctx, arg) {
      // Quote-aware: a command's path or argument may hold spaces ("~/My Notes").
      const words = commandWords(arg, 2); // add <name> <address or command>
      if (words === null) return error("A quote is not closed: close it, or remove it.");
      const [verb = "", ...rest] = words;
      if (!verb) return connectorsReply(await ctx.client.connectors());
      if (verb === "confirm") return ctx.confirmConnector();
      if (verb === "cancel") return ctx.dropConnector();
      if (verb === "add") {
        const parsed = parseConnector(rest);
        if ("error" in parsed) return error(parsed.error);
        return ctx.addConnector(parsed.spec, parsed.needsKey);
      }
      const [name] = rest;
      if (verb === "check" && name && rest.length === 1) {
        const now = await ctx.client.recheckConnector(name);
        // Only a sign-in that ended needs a new one: a service that was down does not.
        return signInEnded(now) ? ctx.signInAgainConnector(name) : connectorLine(now);
      }
      const [, tool] = rest;
      if ((verb === "on" || verb === "off") && name && tool && rest.length === 2) {
        const c = await ctx.client.setConnectorTool(name, tool, verb === "on");
        const said =
          verb === "on"
            ? `Turned on ${name} ${tool}.`
            : `Turned off ${name} ${tool}: Enzo won't use it.`;
        const line = connectorLine(c);
        return [said, typeof line === "string" ? line : line && "text" in line ? line.text : ""]
          .filter(Boolean)
          .join("\n");
      }
      if (verb === "remove" && name && rest.length === 1) {
        const mine = (await ctx.client.connectors()).find((c) => c.name === name);
        await ctx.client.removeConnector(name);
        return removedWords(mine ?? { label: name, has_key: true, sign_in: false });
      }
      return error(`Usage: ${COMMANDS["/connectors"]?.usage}`);
    },
  },
  "/fork": {
    usage: "/fork",
    summary: "continue this chat in a new one from a message you pick; this one stays",
    args: 1,
    optional: true,
    async run(ctx, arg) {
      if (!ctx.chatId) return "Send a message first: there is nothing to fork yet.";
      if (!arg) return ctx.pickFork();
      const turns = Number(arg);
      if (!Number.isInteger(turns) || turns < 1) return error("Usage: /fork");
      return ctx.forkChat(turns);
    },
  },
  "/export": {
    usage: "/export",
    summary: "save this chat as a Markdown file in your Enzo folder",
    args: 0,
    run(ctx) {
      if (!ctx.chatId) return "Send a message first: there is nothing to export yet.";
      return ctx.exportChat();
    },
  },
  "/ideas": {
    usage: "/ideas [add <idea> | done]",
    summary: "things to do some day, yours and Enzo's suggestions: start or dismiss one",
    args: 1,
    optional: true,
    rest: true,
    async run(ctx, arg) {
      if (!arg) return ctx.pickIdeas();
      if (arg === "done") return ideasDone(await ctx.client.ideas("closed"));
      const added = /^add\s+(.+)$/s.exec(arg);
      if (!added?.[1]) return error("Usage: /ideas [add <idea> | done]");
      const kept = await ctx.client.addIdea(added[1]);
      return `Kept in your ideas: “${kept.text}”. /ideas lists them.`;
    },
  },
  "/idea": {
    usage: "/idea <number>",
    summary: "what to do with an idea (the /ideas list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.ideaItem(id) : error("Usage: /ideas");
    },
  },
  "/ideastart": {
    usage: "/ideastart <number>",
    summary: "start an idea in a new chat (the /ideas list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.startIdea(id) : error("Usage: /ideas");
    },
  },
  "/ideadrop": {
    usage: "/ideadrop <number>",
    summary: "dismiss an idea (the /ideas list uses it)",
    args: 1,
    hidden: true,
    async run(ctx, arg) {
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /ideas");
      const idea = await ctx.client.closeIdea(id, "dismissed");
      return idea.source === "enzo"
        ? `Dismissed: ${idea.text}. Enzo won't suggest it again.`
        : `Dismissed: ${idea.text}.`;
    },
  },
  "/feed": {
    usage: "/feed",
    summary: "what Enzo did on its own in every chat: reminders, reports, helpers' results",
    args: 0,
    run: (ctx) => ctx.pickFeed(),
  },
  "/library": {
    usage: "/library [words]",
    summary: "documents, sheets and pages you keep: open, save or remove one",
    args: 1,
    optional: true,
    rest: true,
    run(ctx, words) {
      return ctx.pickLibrary(words);
    },
  },
  "/libitem": {
    usage: "/libitem <number>",
    summary: "what to do with a Library item (the /library list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.libraryItem(id) : error("Usage: /library");
    },
  },
  "/libopen": {
    usage: "/libopen <number>",
    summary: "open a Library item (the /library list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.openLibraryItem(id) : error("Usage: /library");
    },
  },
  "/libsave": {
    usage: "/libsave <number>",
    summary: "save a copy of a Library item (the /library list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.saveLibraryItem(id) : error("Usage: /library");
    },
  },
  "/libremove": {
    usage: "/libremove <number>",
    summary: "move a Library item to the trash, asks first (the /library list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      if (arg === "keep") {
        ctx.keepLibraryItem();
        return null;
      }
      if (arg === "confirm") return ctx.removeLibraryItem();
      const id = Number(arg);
      return Number.isInteger(id) && id > 0 ? ctx.askRemoveLibrary(id) : error("Usage: /library");
    },
  },
  "/stophelper": {
    usage: "/stophelper <number>",
    summary: "stop a helper (the /helpers stop list uses it)",
    args: 1,
    hidden: true,
    async run(ctx, arg) {
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /helpers stop");
      const { stopped, helper } = await ctx.client.stopHelper(id);
      return stopped
        ? `Stopped helper #${id} “${helper.title}”. Its work stopped.`
        : `Helper #${id} was not working any more (${HELPER_STATUS[helper.status]}).`;
    },
  },
  "/workflows": {
    usage: "/workflows [stop]",
    summary: "repeatable plans Enzo runs step by step, and their runs; stop ends one",
    args: 0,
    also: ["stop"],
    async run(ctx, arg) {
      if (arg === "stop") return ctx.pickRun(true);
      const [all, runs] = await Promise.all([ctx.client.workflows(), ctx.client.workflowRuns(5)]);
      return workflowsReply(all, runs);
    },
  },
  "/run": {
    usage: "/run <workflow> [inputs]",
    summary: "start a workflow, its inputs separated by ; (/workflows lists them)",
    args: 1,
    rest: true,
    run(ctx, line) {
      const [name = "", ...rest] = line.split(" ");
      return ctx.startWorkflow(name, rest.join(" "));
    },
  },
  "/runs": {
    usage: "/runs",
    summary: "workflow runs: see each step, its agent and what it used",
    args: 0,
    run: (ctx) => ctx.pickRun(false),
  },
  "/runsteps": {
    usage: "/runsteps <run>",
    summary: "a workflow run's steps (the /runs list uses it)",
    args: 1,
    hidden: true,
    run(ctx, arg) {
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /runs");
      return ctx.pickStep(id);
    },
  },
  "/stoprun": {
    usage: "/stoprun <run>",
    summary: "stop a workflow run (the /workflows stop list uses it)",
    args: 1,
    hidden: true,
    async run(ctx, arg) {
      const id = Number(arg);
      if (!Number.isInteger(id) || id < 1) return error("Usage: /workflows stop");
      const { stopped, run } = await ctx.client.stopWorkflowRun(id);
      return stopped
        ? `Stopped workflow run #${id} “${run.title}”. Its steps stopped.`
        : `Workflow run #${id} was not working any more (${RUN_STATUS[run.status]}).`;
    },
  },
  "/help": {
    usage: "/help",
    summary: "commands and keys",
    args: 0,
    run: () => ({ rows: HELP_ROWS }),
  },
  "/quit": quit,
  "/exit": { ...quit, usage: "/exit", hidden: true },
};

/** Commands as the popup and /help list them. */
export const COMMAND_LIST = Object.entries(COMMANDS)
  .filter(([, c]) => !c.hidden)
  .map(([name, c]) => ({ name, usage: c.usage, summary: c.summary, takesArgument: c.args > 0 }));

export const KEYS: [string, string][] = [
  ["enter", "send"],
  ["\\ then enter", "new line (any terminal)"],
  ["shift+enter", "new line (Kitty, Ghostty, WezTerm, iTerm2)"],
  ["option+enter, ctrl+j", "new line (Terminal.app: Use Option as Meta key)"],
  ["y or n, then enter", "answer an approval card (or type a new message)"],
  ["↑ / ↓", "your earlier messages"],
  ["ctrl+r", "your past chats"],
  ["/", "commands (tab or enter completes)"],
  ["ctrl+p", "all commands"],
  ["esc", "stop the reply (in a helper's chat: the helper) · close a list"],
  ["pgup / pgdn", "scroll the chat"],
  ["select with the mouse", "copies the text"],
  ["ctrl+c", "clear the message · quit when empty"],
  ["ctrl+d, or type exit", "quit"],
];

export const HELP_ROWS: [string, string][] = [
  ...COMMAND_LIST.map((c): [string, string] => [c.usage, c.summary]),
  ["", ""],
  ...KEYS,
];

/**
 * The line as a card's title. Arguments show only when the command takes them as typed: a
 * key pasted after `/login xai` must never be drawn, not even in the echo.
 */
export function echoOf(line: string): string {
  const [name = "", ...args] = line.trim().split(/\s+/);
  const command = COMMANDS[name];
  if (!command) return name.slice(0, 30);
  const joined = args.join(" ");
  // A name typed for /rename is the user's own words, shown as written (cut short).
  if (command.echoWords !== undefined) return [name, ...args.slice(0, command.echoWords)].join(" ");
  if (command.rest) return `${name} ${joined}`.trim().slice(0, 60);
  const fits = args.length <= command.args || (command.also?.includes(joined) ?? false);
  return fits ? [name, ...args].join(" ") : name;
}

/** Run a `/command` line. Failures come back as error replies, never as thrown exceptions. */
export async function runCommand(line: string, ctx: CommandContext): Promise<Reply> {
  const [name = "", ...args] = line.trim().split(/\s+/);
  const command = COMMANDS[name];
  if (!command) return error(`Unknown command: ${name}. Type / to see the commands.`);
  const joined = args.join(" ");
  if (command.rest) {
    if (!joined && !command.optional) return error(`Usage: ${command.usage}`);
    // `exact`: the words as typed (a quoted path keeps its spaces), not re-joined.
    const text = command.exact ? line.trim().slice(name.length).trim() : joined;
    return safely(() => command.run(ctx, text));
  }
  const allowed = command.also?.includes(joined) ?? false;
  const count = command.optional && args.length === 0 ? command.args : args.length;
  if (!allowed && count > command.args && command.tooMany) return error(command.tooMany);
  if (!allowed && count !== command.args) return error(`Usage: ${command.usage}`);
  return safely(() => command.run(ctx, allowed ? joined : (args[0] ?? "")));
}

async function safely(run: () => Reply | Promise<Reply>): Promise<Reply> {
  try {
    return await run();
  } catch (e: unknown) {
    // The gateway's own words, without "/projects failed: HTTP 422:" (#93).
    return error(reasonOf(e));
  }
}

const ADD_CONNECTOR =
  `Usage: /connectors add <${POPULAR.map((p) => p.name).join(" | ")}>: sign in and it is connected\n` +
  "   or: /connectors add <name> <url> [--sign-in | --key] [--header <name>]\n" +
  "   or: /connectors add <name> [--key] [--env <VARIABLE>] <command> [arguments …]";

/** `/connectors add` words: a popular service's name alone (it signs in, #230 D13), or a name,
 * then a URL or a command; `--key` (or a header or a variable for it) opens the hidden key prompt. A key is never typed on the command line. */
export function parseConnector(
  words: string[],
): { spec: ConnectorSpec; needsKey: boolean } | { error: string } {
  const [name, ...rest] = words;
  const known = name && rest.length === 0 ? popular(name) : undefined;
  if (known) {
    return { spec: { name: known.name, url: known.url, sign_in: true }, needsKey: false };
  }
  if (!name || rest.length === 0) return { error: ADD_CONNECTOR };
  const spec: ConnectorSpec = { name };
  let needsKey = false;
  const left: string[] = [];
  for (let i = 0; i < rest.length; i++) {
    const word = rest[i] ?? "";
    // After a command every word is the command's own; around a URL, options are Enzo's.
    const ours = left.length === 0 || /^https?:\/\//.test(left[0] ?? "");
    if (ours && word === "--sign-in") spec.sign_in = true;
    else if (ours && word === "--key") needsKey = true;
    else if (ours && (word === "--header" || word === "--env")) {
      const value = rest[++i];
      if (!value) return { error: ADD_CONNECTOR };
      if (word === "--header") spec.header = value;
      else spec.env = value;
      needsKey = true;
    } else left.push(word);
  }
  const [first, ...args] = left;
  if (!first) return { error: ADD_CONNECTOR };
  if (spec.sign_in && (needsKey || !/^https?:\/\//.test(first))) {
    return { error: "--sign-in is for a URL, and it replaces a key: use one or the other." };
  }
  if (/^https?:\/\//.test(first)) {
    if (args.length > 0) return { error: ADD_CONNECTOR };
    spec.url = first;
  } else {
    spec.command = first;
    if (args.length > 0) spec.args = args;
  }
  return { spec, needsKey };
}

/** The link while the user signs in to a server (its own line: a terminal must never wrap it). */
export function signInWords(name: string, url: string, tip: string | null = null): string {
  const finish = `Finish signing in to ${name} in your browser (Esc cancels).${tip ? ` ${tip}` : ""}`;
  return `${finish} If no page opened, go to:\n${url}`;
}

/** The same for an account ("ChatGPT"): the link again on a line of its own, never wrapped. */
export function finishWords(name: string, url: string): string {
  return `Finish signing in with ${name} in your browser (Esc cancels). If no page opened, go to:\n${url}`;
}

/** GitHub's own page, and the way on when this computer has no browser that can come back. */
export function gitHubWords(url: string): string {
  return `${finishWords("GitHub", url)}\nNo browser on this computer? Press Esc, then: /login github code`;
}

/** Whether the terminal is on another computer than the user's browser: GitHub can't come back. */
export const farFromBrowser = (): boolean => Boolean(process.env.SSH_CONNECTION);

/** GitHub's code and link while the user signs in, each on a line of its own. */
export function codeWords(code: string, url: string): string {
  return `Enter this code on GitHub (Esc cancels):\n${code}\nAt:\n${url}\nIf your browser did not open, go to the link above.`;
}

/** What a server offers, before the user decides: reads run, changes ask first. */
export function previewReply(p: ConnectorPreview): string {
  const head = offerWords(p);
  const lines = p.tools.map((t) => `  ${t.changes ? "✎" : "·"} ${t.name}: ${t.title}`);
  return [head, ...lines, "Add it?"].join("\n");
}

/** One server: its state, tools and where it is. */
export function connectorLine(c: Connector): Reply {
  if (c.state === "working") {
    const off = c.tools.filter((t) => t.on === false).map((t) => t.name);
    const offWords = off.length > 0 ? ` (off: ${off.join(", ")})` : "";
    return `✓ ${c.name} · ${toolsWord(c.tools.length)}${offWords} · ${c.where}`;
  }
  const why = c.detail ?? "checking…";
  const line = `${c.state === "checking" ? "…" : "✗"} ${c.name}: ${why}`;
  return c.state === "checking"
    ? line
    : { text: `${line}\nTry again: /connectors check ${c.name}`, error: true };
}

export function connectorsReply(all: Connector[]): Reply {
  if (all.length === 0) {
    return [
      `Nothing connected here yet. Sign in to one: ${POPULAR.map((p) => p.label).join(", ")}:`,
      "  /connectors add notion",
      "Or add your own MCP server:",
      "  /connectors add <name> <url> --sign-in",
      "  /connectors add <name> <url> --key",
      "  /connectors add <name> <command> [arguments …]",
      "Enzo connects first and shows its tools; nothing is added until you say yes.",
    ].join("\n");
  }
  const lines = all.map((c) => {
    const line = connectorLine(c);
    return typeof line === "string" ? line : line && "text" in line ? line.text : "";
  });
  return ["Your connectors:", ...lines].join("\n");
}

/** What `/memory import` says first: the prompt to ask, and how to bring the answer back. */
export function importHow(prompt: string): Reply {
  return [
    "Ask ChatGPT, Claude or Gemini this:",
    "",
    prompt,
    "",
    "Then type /memory import ChatGPT (or Claude, Gemini), paste its answer after it and press Enter.",
    "Enzo reads it itself (no AI sees it) and shows every line before anything is saved.",
  ].join("\n");
}

/** The import card: every row, ticked or not, with why it is marked (ADR 0064). */
export function importCard(rows: ImportRow[], picked: ReadonlySet<number>): string {
  const lines = rows.map((r) => {
    const locked = r.mark === "secret" || r.mark === "instruction";
    const box = locked ? "✗" : picked.has(r.n) ? "✓" : "·";
    const date = r.learned ? ` (${r.learned})` : "";
    return `${box} ${r.n}. ${r.text}${date}${r.note ? ` — ${r.note}` : ""}`;
  });
  return [
    ...lines,
    "",
    "✓ saved · not saved ✗ never saved. Change: /memory import tick 2 5 · /memory import untick 1",
  ].join("\n");
}

/** Headings for each kind of memory, in the order /memory and Memory.md show them. */
export const MEMORY_KINDS: [Remembered["kind"], string][] = [
  ["about", "About you"],
  ["preference", "Preferences"],
  ["person", "People"],
  ["decision", "Decisions"],
  ["fact", "Other facts"],
];

/** A memory as one line: "Priya: Sister, lives in Austin." */
export const memoryLine = (m: Remembered) => (m.about ? `${m.about}: ${m.text}` : m.text);

/** Where it came from, and how Enzo uses it: "  you said, 20 Nov 2026 · always in mind · #3". */
const memoryFrom = (m: Remembered) =>
  `  ${m.source}${m.quiet ? " · quiet" : ""}${m.always ? " · always in mind" : ""} · #${m.id}`;

/** What /memory shows: each memory under its kind, with where it came from (spec §15.2). */
export function memoryReply({ memories, file, search }: MemoryList): Reply {
  // The path on a line of its own: a terminal wraps it at a "/" otherwise (#56).
  const copy = file ? ["A copy you can read and edit by hand:", file] : [];
  const meaning = search ? ["", search] : [];
  if (memories.length === 0) {
    return [
      "Enzo remembers nothing yet. Tell it something, like “remember I prefer window seats”.",
      ...copy,
      ...meaning,
    ].join("\n");
  }
  const lines: string[] = [];
  for (const [kind, heading] of MEMORY_KINDS) {
    const group = memories.filter((m) => m.kind === kind);
    if (group.length === 0) continue;
    if (lines.length > 0) lines.push("");
    lines.push(heading);
    for (const m of group) {
      lines.push(`• ${memoryLine(m)}`, memoryFrom(m));
    }
  }
  lines.push(
    "",
    "To change one, just tell Enzo. /forget removes one.",
    "/memory quiet <number> keeps one but never brings it up; /memory unquiet <number> undoes it.",
    ...(memories.some((m) => m.always)
      ? ["“Always in mind” goes with every message: /memory always <number> off stops it."]
      : []),
    ...copy,
    ...meaning,
  );
  return lines.join("\n");
}

/** What /projects shows: the folders Enzo may work in. */
export function projectsReply(projects: Project[]): Reply {
  if (projects.length === 0) {
    return [
      "No code projects yet. Enzo works only in folders you let it use.",
      "Add one with /projects add ~/code/app, or ask Enzo to work on one.",
    ].join("\n");
  }
  const lines = ["Enzo may work in these folders:"];
  for (const p of projects) {
    lines.push(`• ${p.name} · #${p.id}${p.notes ? ` · uses ${p.notes}` : ""}`, `  ${p.folder}`);
  }
  lines.push(
    "",
    "Every change, command and commit still asks you first. /projects remove <number> stops one.",
  );
  return lines.join("\n");
}

/** A privacy rule as one line: "Don't mention my health to anyone (every chat)". */
export const ruleLine = (r: PrivacyRule) =>
  `${r.text} (${r.scope === "all" ? "every chat" : "this chat"})`;

/** What /privacy shows: the rules that hold in this chat, what each covers, in whose words. */
/** About you (ADR 0061): the user's standing instructions, or how to write them. */
/** Enzo's persona: its name, its character, and how to change them (ADR 0081). */
export function personaReply(p: Persona): Reply {
  const lines = [`${FACE.idle} ${p.name}${p.name === DEFAULT_NAME ? "" : " (runs on Enzo)"}`, ""];
  for (const preset of p.presets) {
    const mark = preset.id === p.preset ? "●" : "○";
    lines.push(`${mark} ${preset.label} (/persona ${preset.id}): ${preset.blurb}`);
  }
  if (p.preset === "own" && p.words.text) lines.push("", p.words.text);
  if (p.problem) lines.push("", `Not used: ${p.problem}.`);
  lines.push(
    "",
    "Rename: /persona name <name> · back to Enzo: /persona name · your own words: /persona edit",
  );
  return lines.join("\n");
}

export function aboutReply(about: AboutYou): Reply {
  if (!about.text)
    return "Nothing about you yet. Write how you like answers and what Enzo should always keep in mind (up to 3,000 characters): /about edit";
  const problem = about.problem ? `\nNot used: ${about.problem}.` : "";
  return `About you (sent with every message; change it with /about edit):${problem}\n\n${about.text}`;
}

/** The playbooks Enzo follows (ADR 0050): the user's own first, then the built-in ones. */
export function playbooksReply(list: PlaybookList): Reply {
  const mine = list.playbooks.filter((p) => p.source === "yours");
  const builtIn = list.playbooks.filter((p) => p.source === "built-in");
  const lines = [
    mine.length
      ? `Your playbooks (${list.folder}):`
      : `No playbooks of your own yet (${list.folder}).`,
  ];
  for (const p of mine) {
    const replaces = p.replaces_builtin ? " · replaces the built-in one" : "";
    lines.push(
      p.problem ? `• ${p.name}: not followed: ${p.problem}` : `• ${p.name}: ${p.title}${replaces}`,
    );
  }
  lines.push("", "Built in (read-only; edit one to make your own copy):");
  for (const p of builtIn) lines.push(`• ${p.name}: ${p.title}`);
  lines.push(
    "",
    "/playbooks show <name> · edit <name> · delete <name>. Enzo also offers to save one when you ask for the same thing again and again.",
  );
  return lines.join("\n");
}

/** What the user approved for this session in this chat (ADR 0049), numbered to revoke. */
export function approvalsReply(all: SessionApproval[]): Reply {
  if (all.length === 0) {
    return "Nothing is approved for this session in this chat: Enzo asks before each action.";
  }
  const lines = ["Approved for this session in this chat (until Enzo restarts):"];
  all.forEach((g, i) => {
    lines.push(`${i + 1}. ${g.words}`);
  });
  lines.push("", "/approvals revoke <number> makes Enzo ask again (revoke all: every one).");
  return lines.join("\n");
}

export function privacyReply(rules: PrivacyRule[]): Reply {
  if (rules.length === 0) {
    return [
      "No privacy rules yet. Enzo still shares only what others need to act.",
      "Tell Enzo a rule, like “don't mention my health to anyone” or “in this chat never bring up work”.",
    ].join("\n");
  }
  const lines = ["Enzo never shares these with anyone outside this chat:"];
  for (const r of rules) {
    lines.push(`• ${ruleLine(r)} · #${r.id}`, `  covers ${r.covers} · you said “${r.quote}”`);
  }
  lines.push("", "To change one, just tell Enzo. /privacy lift removes one.");
  return lines.join("\n");
}

/** A goal's first line: "Renew my passport · due Tue 15 Dec 2026 · #3". */
function goalLine(g: Goal): string {
  const when =
    g.status === "open"
      ? g.due
        ? ` · due ${g.due}`
        : ""
      : g.status === "done"
        ? " · done"
        : " · given up";
  return `• ${g.title}${when} · #${g.id}`;
}

/** What /media shows: today's spending against the limit, what was made, and which accounts
 * can make images and videos (ADR 0045). */
export function mediaReply(m: MediaOverview, done?: string): Reply {
  const spent = dollarWords(m.spent_today_usd);
  const against =
    m.limit_usd === null
      ? `${spent} (no daily limit)`
      : `${spent} of your ${dollarWords(m.limit_usd)} daily limit${m.limit_chosen ? "" : " (Enzo's default)"}`;
  const lines = done ? [done] : [];
  lines.push(`Images and videos today: ${against}`, `${m.made_today} made today.`);
  if (m.unknown_costs_today > 0) lines.push(`${m.unknown_costs_today} had no known cost.`);
  for (const r of m.recent.slice(0, 5)) {
    const cost = r.cost_usd === null ? "cost unknown" : dollarWords(r.cost_usd);
    const what = r.outcome === "made" ? (r.path ?? r.kind) : `${r.outcome}: ${r.error ?? ""}`;
    lines.push(`· ${r.kind} · ${r.account} ${r.model} · ${cost} · ${what}`);
  }
  for (const k of m.makers) {
    const state = !k.available ? "not available" : k.connected ? "ready" : "not connected";
    lines.push(`  ${k.kind} · ${k.account} ${k.model} · ${state}${k.price ? ` · ${k.price}` : ""}`);
  }
  lines.push("Change the limit with /media limit <dollars> (or off).");
  return lines.join("\n");
}

/** What /context shows (EZ-12): the total against the summary point, then each part. */
export function contextReply(use: ContextUse): Reply {
  const [total, ...rest] = contextLines(use);
  const why = rest.pop();
  return [`Context: ${total}`, ...rest.map((line) => `• ${line}`), why].join("\n");
}

/** What /usage shows: today, the week and the month, what Enzo spent on its own, then by
 * model, the chats that cost most, and the last days. */
export function spendingReply(s: Spending): Reply {
  if (s.total.calls === 0) return `Enzo has not used a model in the last ${s.days} days.`;
  const line = (sp: Spend) => `${spendWords(sp)} · ${spendTokens(sp)}`;
  const lines = [
    `Today: ${line(s.today)}`,
    `Last 7 days: ${line(s.week)}`,
    `Last ${s.days} days: ${line(s.total)}`,
  ];
  if (s.by_enzo.calls > 0)
    lines.push(`On its own (scheduled tasks, watches, helpers): ${spendWords(s.by_enzo)}`);
  lines.push("", "By model:");
  for (const m of s.per_model) lines.push(`· ${m.model} (${m.provider}) · ${line(m.spend)}`);
  lines.push("", "Chats that cost most:");
  for (const c of s.top_chats) {
    lines.push(`· ${spentChatName(c)}${c.by_enzo ? " (Enzo's own)" : ""} · ${spendWords(c.spend)}`);
  }
  lines.push("", "By day (last 7 days):");
  for (const d of s.per_day.slice(0, 7)) lines.push(`· ${dayWords(d.day)} · ${line(d.spend)}`);
  return lines.join("\n");
}

/** What /goals shows: each open goal with its steps (done ones with their evidence), its
 * check-ins and its folder; with `done`, the finished ones and why each was closed. */
export function goalsReply({ goals, file }: GoalList, done = false): Reply {
  const copy = file ? ["A read-only copy:", file] : [];
  if (goals.length === 0) {
    const none = done
      ? "No finished goals yet."
      : "No open goals. Tell Enzo what you are working toward, like “I need to renew my passport by December”.";
    return [none, ...(done ? [] : ["/goals done lists finished ones."])].join("\n");
  }
  const lines: string[] = [done ? "Finished goals" : "Open goals"];
  for (const g of goals) {
    lines.push(goalLine(g));
    if (done) {
      if (g.closing) lines.push(`  ${g.closing.said}: ${g.closing.evidence ?? ""}`.trimEnd());
      continue;
    }
    for (const s of g.steps) {
      lines.push(s.done ? `  ✓ ${s.text} (${s.evidence?.said ?? "done"})` : `  ○ ${s.text}`);
    }
    for (const c of g.check_ins) {
      lines.push(`  Check-in: ${c.schedule}${c.next ? ` (next ${c.next})` : ""}`);
    }
    if (g.folder) lines.push(`  In ${g.folder}`);
  }
  lines.push(
    "",
    done
      ? "To track one again, just tell Enzo."
      : "To change one, just tell Enzo. /goals done lists finished ones.",
    ...copy,
  );
  return lines.join("\n");
}

/** How a helper is doing, in words. */
export const HELPER_STATUS: Record<Helper["status"], string> = {
  working: "working",
  waiting: "waits for your approval",
  done: "finished",
  failed: "could not finish",
  stopped: "stopped",
  interrupted: "interrupted",
};

/** A helper's line in the lists: "working · 4 steps · 312k of 1.0M tokens · $0.02". */
export function helperLine(h: Helper): string {
  const steps = `${h.steps} step${h.steps === 1 ? "" : "s"}`;
  const limit = h.token_limit ? ` of ${formatTokens(h.token_limit)}` : "";
  const tokens = h.tokens ? [`${formatTokens(h.tokens)}${limit} tokens`] : [];
  const estimate = h.plan_estimate_usd;
  const onKey = estimate ? ` (≈ ${formatMoney(estimate)} on an API key)` : "";
  const cost = h.plan ? `ChatGPT plan${onKey}` : h.cost_usd === null ? "cost unknown" : null;
  const spent = cost ?? (h.cost_usd ? `$${h.cost_usd.toFixed(2)}` : null);
  const asks = h.status === "waiting" && h.waiting ? `: ${h.waiting}` : "";
  const parts = [`${HELPER_STATUS[h.status]}${asks}`, steps, ...tokens];
  return [...parts, ...(spent ? [spent] : [])].join(" · ");
}

/** A reminder or task as one line: "Fri 21 Nov 09:00 · Call mom". */
/** "Fri 21 Nov 09:00 · Call mom", or "paused · Call mom" for one paused in the app (ADR 0108). */
export const scheduledLine = (r: Scheduled) =>
  `${r.status === "paused" ? "paused" : (r.next ?? "soon")} · ${r.text}`;

/** A watch as one line: "on · the kettle's price · #3". */
export const watchLine = (w: Watch) => `${w.status} · ${w.what} · #${w.id}`;

const STOPPED_WHY: Record<string, string> = {
  rate_limited: "the site or service said too many requests",
  auth: "its sign-in was refused or is missing",
  failing: "its checks kept failing",
};

function watchLines(w: Watch): string[] {
  const lines = [`• ${watchLine(w)}`, `  ${w.checks}; wakes Enzo when ${w.change}`];
  if (w.reads) lines.push(`  Last read: ${w.reads}${w.read_at ? ` (${w.read_at})` : ""}`);
  if (w.status === "stopped") {
    const why = STOPPED_WHY[w.stop_reason ?? ""] ?? "it stopped";
    lines.push(`  Stopped: ${why}${w.last_error ? ` (${w.last_error})` : ""}`);
  }
  if (w.status === "on" && w.next_check) lines.push(`  Next check: ${w.next_check}`);
  return lines;
}

/** What /watches shows: each watch, what it last read, and how to turn one on or stop it. */
export function watchesReply(watches: Watch[]): Reply {
  if (watches.length === 0) {
    return [
      "Enzo is not watching anything. Ask, like “tell me when the kettle on shop.example is under $40” or “tell me when a new email from the airline arrives”.",
    ].join("\n");
  }
  const lines = ["Watches", ...watches.flatMap(watchLines)];
  lines.push("", "/enable turns one on (after showing what it reads now). /cancel stops one.");
  return lines.join("\n");
}

/** What /enable shows before asking: what the watch reads right now and what counts. */
export function checkReply(c: WatchCheck): Reply {
  return [
    `Watch #${c.watch.id}: ${c.watch.what}`,
    `Right now it reads: ${c.reads}${c.checked_at ? ` (checked ${c.checked_at})` : ""}`,
    `It wakes Enzo when ${c.change}; unchanged checks stay silent.`,
    `${c.watch.checks}${c.watch.ends ? `, ${c.watch.ends}` : ""}. Then: ${c.watch.on_change}`,
  ].join("\n");
}

/** What /scheduled shows: reminders, then tasks, each soonest first, with its schedule; then
 * the watches. */
export function scheduledReply(all: Scheduled[], watches: Watch[] = []): Reply {
  if (all.length === 0 && watches.length === 0) {
    return [
      "Nothing scheduled yet. Ask Enzo, like “remind me Friday at 9 to call mom” or “every weekday at 8, check the weather and tell me”.",
    ].join("\n");
  }
  const lines: string[] = [];
  for (const [kind, heading] of [
    ["reminder", "Reminders"],
    ["task", "Scheduled tasks"],
    ["brief", "Daily brief"],
  ] as const) {
    const group = all.filter((r) => r.kind === kind);
    if (group.length === 0) continue;
    if (lines.length > 0) lines.push("");
    lines.push(heading);
    for (const r of group) {
      const stop = r.stop_when ? `, until ${r.stop_when}` : "";
      lines.push(`• ${scheduledLine(r)}`, `  ${r.schedule}${stop} · #${r.id}`);
    }
  }
  if (watches.length > 0) {
    if (lines.length > 0) lines.push("");
    lines.push("Watches", ...watches.flatMap(watchLines));
  }
  lines.push("", "To change one, just tell Enzo. /cancel removes one.");
  return lines.join("\n");
}

/** How a workflow run is doing, in words. */
export const RUN_STATUS: Record<WorkflowRun["status"], string> = {
  running: "working",
  waiting: "waits for your approval",
  done: "finished",
  failed: "could not finish",
  stopped: "stopped",
  interrupted: "interrupted",
};

/** How a step went, in words. */
export const STEP_STATUS: Record<WorkflowStep["status"], string> = {
  pending: "not started",
  working: "working",
  waiting: "waits for your approval",
  done: "done",
  failed: "could not finish",
  stopped: "stopped",
  interrupted: "interrupted",
  skipped: "skipped",
};

/** What something used: "$0.02", "ChatGPT plan", "cost unknown", or nothing for no charge. */
function spent(cost: number | null, plan: boolean): string | null {
  if (plan) return "ChatGPT plan";
  if (cost === null) return "cost unknown";
  return cost ? formatMoney(cost) : null;
}

/** A run's line in the lists: "finished · 3 of 3 steps · $0.02". */
export function workflowRunLine(r: WorkflowRun): string {
  const cost = spent(r.cost_usd, r.plan);
  return [
    RUN_STATUS[r.status],
    `${r.steps_done} of ${r.steps} steps`,
    ...(cost ? [cost] : []),
  ].join(" · ");
}

/** How a step went, in a few words: "done · 3.4s", "waits for your approval: Post a note". */
export function stepLine(s: WorkflowStep): string {
  const asks = s.status === "waiting" && s.waiting ? `: ${s.waiting}` : "";
  return [`${STEP_STATUS[s.status]}${asks}`, ...(s.ms !== null ? [formatDuration(s.ms)] : [])].join(
    " · ",
  );
}

/** The agent behind a step and what it used: "gpt-6.2-mini · 1 tool step · 1,388 tokens ·
 * $0.01 · 3.4s"; empty for a step that never started. */
export function stepFacts(s: WorkflowStep): string {
  const parts: string[] = [];
  if (s.models.length > 0) parts.push(s.models.join(", "));
  if (s.tool_calls > 0) parts.push(`${s.tool_calls} tool step${s.tool_calls === 1 ? "" : "s"}`);
  const tokens = s.input_tokens + s.output_tokens;
  if (tokens > 0) parts.push(`${formatTokens(tokens)} tokens`);
  const cost = s.calls > 0 ? spent(s.cost_usd, s.plan) : null;
  if (cost) parts.push(cost);
  if (s.ms !== null) parts.push(formatDuration(s.ms));
  return parts.join(" · ");
}

/** A step's place in its run: "1.2" for the second item of the first step, "2" for a step. */
export function stepNumber(run: WorkflowRunDetail, s: WorkflowStep): string {
  const fanned = run.plan_steps[s.index]?.each;
  return fanned ? `${s.index + 1}.${s.item_index + 1}` : `${s.index + 1}`;
}

/** What a run's steps show: each step, how it went, its agent and what it used, its output's
 * first line; then the result, or why the run did not finish. */
export function runReply(run: WorkflowRunDetail): Reply {
  const lines = [
    `${run.title} · run #${run.id} · version ${run.version} · ${workflowRunLine(run)}`,
  ];
  for (const st of run.step_runs) {
    lines.push(`${stepNumber(run, st)}. ${st.title}: ${stepLine(st)}`);
    const facts = stepFacts(st);
    if (facts) lines.push(`   by ${facts}`);
    const said = st.output?.split("\n").find((l) => l.trim());
    if (said && st.status === "done") {
      lines.push(`   “${said.length > 90 ? `${said.slice(0, 89)}…` : said}”`);
    }
  }
  if (run.status === "done" && run.result) lines.push("", run.result);
  if (run.error) lines.push("", `Why: ${run.error}`);
  return lines.join("\n");
}

/** What /workflows shows: each workflow, how to start it, and the latest runs. */
export function workflowsReply(workflows: Workflow[], runs: WorkflowRun[]): Reply {
  if (workflows.length === 0) return "No workflows yet.";
  const lines = ["Workflows"];
  for (const w of workflows) {
    lines.push(`• ${w.title} (version ${w.version})`, `  ${w.about}`, `  ${w.usage}`);
    if (w.needs) lines.push(`  ${w.needs}`);
  }
  if (runs.length > 0) {
    lines.push("", "Latest runs");
    for (const r of runs) lines.push(`• #${r.id} ${r.title} · ${workflowRunLine(r)}`);
  }
  lines.push(
    "",
    "Or just ask Enzo, like “compare these kettles: …”. /runs shows a run's steps; /workflows stop stops one.",
  );
  return lines.join("\n");
}

/** Someone by number ("2", "#2") or by a name or other name; or why not. */
export function findPerson({ people }: PeopleList, asked: string): Person | string {
  const wanted = asked.trim().replace(/^#/, "");
  const id = Number(wanted);
  if (Number.isInteger(id) && id > 0) {
    return (
      people.find((p) => p.id === id) ??
      `Enzo knows no one numbered #${id}. /people lists everyone.`
    );
  }
  const key = wanted.toLocaleLowerCase();
  const named = people.filter((p) =>
    [p.name, ...p.aliases].some((n) => n.toLocaleLowerCase() === key),
  );
  const found =
    named.length > 0
      ? named
      : people.filter((p) => p.name.toLocaleLowerCase().split(/\s+/)[0] === key);
  if (found.length === 1) return found[0] as Person;
  if (found.length > 1) {
    return `More than one person is called ${wanted}: ${found.map((p) => `#${p.id}`).join(", ")}.`;
  }
  return `Enzo knows no one called ${wanted}. /people lists everyone.`;
}

/** A person's first line: "Priya (your sister) · #2". */
function personLine(p: Person): string {
  const who = p.relation ? ` (your ${p.relation})` : "";
  return `• ${p.name}${who} · #${p.id}`;
}

/** What /people shows: everyone, with a few words each, and how to open one. */
export function peopleReply({ people, file }: PeopleList): Reply {
  if (people.length === 0) {
    return [
      "Enzo knows no one in your life yet. Tell it, like “my sister Priya is vegetarian” or “Sam is my manager; Sam’s birthday is 2 June”.",
    ].join("\n");
  }
  const lines = ["People in your life"];
  for (const p of people) {
    lines.push(personLine(p));
    const about = [
      ...(p.aliases.length > 0 ? [`also ${p.aliases.join(", ")}`] : []),
      ...(p.birthday ? [`birthday ${p.birthday}`] : []),
      `${p.facts.length} fact${p.facts.length === 1 ? "" : "s"}`,
      ...(p.tracked.length > 0 ? [`${p.tracked.length} tracked`] : []),
    ];
    lines.push(`  ${about.join(" · ")}`);
  }
  lines.push(
    "",
    "/people <name> shows what Enzo knows about someone.",
    ...(file ? ["Your copy:", file] : []),
  );
  return lines.join("\n");
}

/** What /people <name> shows: every fact with where it came from, ties, links, tracked. */
export function personReply(p: Person, file: string | null = null): Reply {
  const lines = [`${p.name}${p.relation ? ` (your ${p.relation})` : ""} · #${p.id}`];
  if (p.aliases.length > 0) lines.push(`Also called: ${p.aliases.join(", ")}`);
  for (const f of p.facts) {
    if (f.kind === "relation") continue;
    lines.push(`• ${f.line}`, `  ${f.source} · #${f.id}`);
  }
  for (const t of p.ties.filter(
    (t) => !p.facts.some((f) => f.kind === "tie" && t.endsWith(f.text)),
  )) {
    lines.push(`• ${t}`);
  }
  for (const l of p.links) {
    lines.push(
      `• ${l.kind[0]?.toUpperCase()}${l.kind.slice(1)}: ${l.text} (${l.status}${l.next ? `, next ${l.next}` : ""})`,
    );
  }
  for (const t of p.tracked)
    lines.push(`• Tracked: ${t.title} (${t.status === "open" ? t.what : t.status})`);
  if (lines.length === 1) lines.push("Nothing else known yet.");
  lines.push("", `To change something, just tell Enzo${file ? `, or edit ${file}.` : "."}`);
  return lines.join("\n");
}

/** What /tracked shows: open items soonest first (or settled ones, with why). */
export function trackedReply(items: TrackedItem[], done = false): Reply {
  if (items.length === 0) {
    return done
      ? "Nothing settled yet."
      : [
          "Nothing tracked. Tell Enzo, like “Sam borrowed my blue jacket” or “I'm waiting for a refund from Acme”.",
          "/tracked done lists settled ones.",
        ].join("\n");
  }
  const lines = [done ? "Settled and dropped" : "What you're keeping track of"];
  for (const t of items) {
    lines.push(`• ${t.title} · #${t.id}`);
    if (done) {
      if (t.closing) lines.push(`  ${t.closing}`);
      continue;
    }
    const about = [t.what, ...(t.due ? [`due ${t.due}`] : []), ...(t.remains ? [t.remains] : [])];
    lines.push(`  ${about.join(" · ")}`);
  }
  lines.push(
    "",
    done
      ? "To track one again, just tell Enzo."
      : "When one is settled, just tell Enzo. /tracked done lists settled ones.",
  );
  return lines.join("\n");
}

/** Ideas that were started or dismissed, most recent first. */
export function ideasDone(ideas: Idea[]): Reply {
  if (ideas.length === 0) return "No started or dismissed ideas yet.";
  return {
    rows: ideas.map((i): [string, string] => [
      i.status === "started" ? "started" : "dismissed",
      i.source === "enzo" ? `${i.text} (Enzo's suggestion)` : i.text,
    ]),
  };
}
