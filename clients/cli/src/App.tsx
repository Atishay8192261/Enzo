import {
  type AboutClient,
  type AccountsClient,
  type ApprovalsClient,
  browserSign,
  type ChatClient,
  type ChatsClient,
  type ConnectorsClient,
  type ConnectorToolsClient,
  type ContextClient,
  type ConversationMemory,
  canSeeImages,
  computerSign,
  DEFAULT_NAME,
  draftText,
  type FeedClient,
  feedPlace,
  feedText,
  fileSize,
  forkPoints,
  GOOGLE_SETUP_DOC,
  type GoalsClient,
  googleWaiting,
  type HelpersClient,
  type IdeasClient,
  type ImagesClient,
  type ImportClient,
  importedWords,
  type LibraryClient,
  type LoginsClient,
  type MediaClient,
  type MemoryClient,
  type MessageDraft,
  NOTHING_RUNNING,
  type PeopleClient,
  type PersonaClient,
  type PlaybooksClient,
  type PrivacyClient,
  type ProjectsClient,
  popular,
  type QuietClient,
  type RunningLine,
  readsOf,
  reasonOf,
  runningNow,
  type ScheduleClient,
  type SetupClient,
  type SpendingClient,
  type Start,
  type StoredImagesClient,
  sessionChoice,
  signInToConnector,
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  signInWithTavily,
  TEMPORARY_SIGN,
  type TrashClient,
  tipFor,
  toolsWord,
  useChat,
  usesEnzosGoogle,
  type WorkflowsClient,
} from "@enzo/chat";
import type {
  ChatSearch,
  ChatSummary,
  ConnectorSpec,
  FeedItem,
  GoogleAccess,
  Helper,
  Idea,
  ImportRow,
  LibraryItem,
  Playbook,
  PrivacyRule,
  ProviderConnection,
  Remembered,
  Scheduled,
  UpdateStatus,
  Watch,
  WatchCheck,
  WorkflowRun,
  WorkflowRunDetail,
} from "@enzo/sdk";
import type { ScrollBoxRenderable } from "@opentui/core";
import { useKeyboard, useRenderer, useTerminalDimensions } from "@opentui/react";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApprovalCard } from "./Approval.tsx";
import { openInBrowser } from "./browser.ts";
import {
  ago,
  chatTitle,
  Header,
  Home,
  SIDEBAR_AUTO_WIDTH,
  SIDEBAR_WIDTH,
  Sidebar,
  StatusBar,
  UpdateLine,
} from "./Chrome.tsx";
import { type Copy, lastCodeBlock } from "./clipboard.ts";
import {
  type CommandContext,
  checkReply,
  codeWords,
  connectorLine,
  type ErrorReply,
  echoOf,
  farFromBrowser,
  finishWords,
  gitHubWords,
  helperLine,
  importCard,
  memoryLine,
  type PickerKind,
  previewReply,
  type Reply,
  ruleLine,
  runCommand,
  runReply,
  scheduledLine,
  signedOut,
  signInWords,
  stepLine,
  stepNumber,
  watchLine,
  workflowRunLine,
} from "./commands.ts";
import { playbookRun, suggest } from "./complete.ts";
import {
  type ClipboardImage,
  type ImageAttacher,
  readClipboardImage,
  uploadDocument,
  uploadFile,
} from "./images.ts";
import { KeyPrompt } from "./KeyPrompt.tsx";
import { downloadsDir, itemChoices, libraryChoices, openCopy, saveCopy } from "./library.ts";
import type { Restart } from "./memory.ts";
import { type Choice, Picker } from "./Picker.tsx";
import { Prompt } from "./Prompt.tsx";
import { Setup } from "./Setup.tsx";
import { SignInPrompt } from "./SignInPrompt.tsx";
import { type Card, CommandCard, EnzoHeader, Item, ReplyBlock, Thinking } from "./Transcript.tsx";
import { type ImageProtocol, ImagesContext, type KnownImage } from "./terminalImages.ts";
import { COLOR, markdownStyle } from "./theme.ts";
import { RESTART_CODE, restartNeeded, type UpdateClient, updateLine } from "./update.ts";
import { Waiting } from "./Waiting.tsx";

/** Everything the command palette offers (Ctrl+P), each as the command it runs (#35). */
export const PALETTE: Choice[] = [
  { label: "New chat", description: "this one stays saved", value: "/new" },
  { label: "Choose a model", description: "or a tier, or smart routing", value: "/model" },
  { label: "Connect an account", description: "ChatGPT plan or an API key", value: "/login" },
  { label: "Disconnect an account", value: "/logout" },
  { label: "Accounts", description: "what is connected", value: "/connections" },
  {
    label: "Set up Enzo",
    description: "accounts, search, Google, GitHub",
    value: "/setup",
  },
  { label: "Models by tier", description: "fast, balanced, powerful", value: "/models" },
  { label: "Copy the last reply", value: "/copy" },
  { label: "Copy the last code block", value: "/copy code" },
  { label: "Send my last message again", description: "if it did not go through", value: "/retry" },
  { label: "Show or hide the side panel", value: "/sidebar" },
  { label: "Message details", description: "show or hide times, tokens, cost", value: "/details" },
  { label: "Memory", description: "what Enzo remembers about you", value: "/memory" },
  { label: "Forget a memory", description: "remove something Enzo remembers", value: "/forget" },
  { label: "Privacy rules", description: "what Enzo never shares", value: "/privacy" },
  { label: "Code projects", description: "folders Enzo may work in", value: "/projects" },
  { label: "Lift a privacy rule", description: "asks first", value: "/privacy lift" },
  { label: "Goals", description: "what you are working toward", value: "/goals" },
  {
    label: "Library",
    description: "documents, sheets and pages you keep",
    value: "/library",
  },
  { label: "Finished goals", description: "done or given up", value: "/goals done" },
  { label: "People", description: "the people in your life Enzo knows", value: "/people" },
  { label: "Tracked", description: "lent, borrowed, owed, waited for", value: "/tracked" },
  { label: "Scheduled", description: "reminders and tasks still to come", value: "/scheduled" },
  { label: "Cancel a reminder, task or watch", description: "asks first", value: "/cancel" },
  { label: "Watches", description: "what Enzo watches for a change", value: "/watches" },
  {
    label: "Turn on a watch",
    description: "shows what it reads now, asks first",
    value: "/enable",
  },
  { label: "Helpers", description: "long work handed to helpers", value: "/helpers" },
  { label: "Stop a helper", value: "/helpers stop" },
  {
    label: "Workflows",
    description: "repeatable plans Enzo runs step by step",
    value: "/workflows",
  },
  { label: "Workflow runs", description: "each step, its agent and what it used", value: "/runs" },
  { label: "Stop a workflow run", value: "/workflows stop" },
  { label: "Help", description: "commands and keys", value: "/help" },
  { label: "Quit", description: "or type exit, or ctrl+d", value: "/quit" },
];

const PICKER_TITLE: Record<PickerKind | "palette", string> = {
  palette: "Commands",
  model: "Choose a model",
  login: "Connect an account",
  logout: "Disconnect an account",
  chats: "Your chats",
  delete: "Move this chat to the trash?",
  erase: "Delete this chat forever? It can't be undone",
  emptytrash: "Empty the trash? It can't be undone",
  memory: "Forget which memory?",
  forget: "Forget this? Enzo's past replies keep their own words.",
  reminders: "Cancel which one?",
  cancel: "Cancel this?",
  rules: "Lift which privacy rule?",
  lift: "Lift this rule?",
  helpers: "Your helpers: open one's chat",
  stophelper: "Stop which helper?",
  running: "Running now: pick one to stop or cancel",
  watches: "Turn on which watch?",
  enable: "Turn this watch on?",
  runs: "Workflow runs: see one's steps",
  stoprun: "Stop which workflow run?",
  steps: "Steps: open one's chat",
  library: "Your Library: pick one",
  libitem: "What to do with it?",
  libremove: "Move it to the trash?",
  playbookdelete: "Delete this playbook?",
  feed: "What Enzo did on its own: open one's chat",
  ideas: "Your ideas: pick one",
  idea: "What to do with it?",
  connector: "Add this connector?",
  fork: "Fork from which message? It and its reply go into the new chat",
  import: "Save these memories?",
  found: "Chats that match: open one",
};

/** Waits before opening the live event stream again: from this, doubling, up to the max. */
const RETRY_MIN_MS = 1000;
const RETRY_MAX_MS = 30_000;
/** A newer Enzo: how often to ask the gateway, and how to wait while it restarts on one. */
const UPDATE_EVERY_MS = 60 * 60 * 1000;
const UPDATE_POLL_MS = 1000;
const UPDATE_WAIT_MS = 3 * 60 * 1000;

/** Wait, unless the app closes first. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

/** Shown while Enzo drives the browser for this chat (ADR 0027): where, and how to stop it. */
export function BrowserSign({ site }: { site: string }) {
  return (
    <box paddingLeft={1} marginTop={1} flexShrink={0}>
      <text>
        <span fg={COLOR.warn}>● {browserSign(site)}</span>
        <span fg={COLOR.dim}> · esc stops it</span>
      </text>
    </box>
  );
}

/**
 * The terminal's bell: a sound, or a flash or a Dock bounce, as the terminal is set up. The
 * gateway already shows a desktop notification for the same card, so this is not OpenTUI's
 * `triggerNotification` (a second one, and only in terminals that answer its query). OpenTUI
 * has no bell of its own, so the one byte goes straight to stdout.
 */
function ringBell(): void {
  process.stdout.write("\x07");
}

/** Shown while Enzo uses the computer for this chat (ADR 0035): which app, and how to stop it. */
export function ComputerSign({ app }: { app: string }) {
  return (
    <box paddingLeft={1} marginTop={1} flexShrink={0}>
      <text>
        <span fg={COLOR.warn}>● {computerSign(app)}</span>
        <span fg={COLOR.dim}> · esc stops it</span>
      </text>
    </box>
  );
}

/** Shown for as long as a temporary chat is open (ADR 0065): what it means, and the way out. */
export function TemporarySign() {
  return (
    <box paddingLeft={1} marginTop={1} flexShrink={0}>
      <text>
        <span fg={COLOR.dim}>◌ {TEMPORARY_SIGN}</span>
        <span fg={COLOR.dim}> · /keep keeps it</span>
      </text>
    </box>
  );
}

/** Typed alone and sent with Enter while an approval card is open: the answer to the card. */
export const APPROVAL_WORDS: Record<string, boolean> = { y: true, yes: true, n: false, no: false };
/** Typed alone with a card open: approve for this session (ADR 0049). */
const SESSION_WORDS = new Set(["s", "session"]);

/** Typing one of these words alone quits, like a shell (no slash needed). */
const QUIT_WORDS = new Set(["exit", "quit"]);

/** A card that a running command can show and then update (sign-in progress, key checks). */
interface CardHandle {
  show(reply: Exclude<Reply, null>): void;
}

export function App({
  client,
  memory,
  onQuit,
  openUrl = openInBrowser,
  copy = async () => false,
  version = "dev",
  gatewayUrl = "http://127.0.0.1:8787",
  healthEveryMs,
  start = "fresh",
  readClipboard = readClipboardImage,
  showImages = "off",
  downloads = downloadsDir,
  setup = "auto",
  bell = ringBell,
  onRestart = () => {},
  draft = "",
}: {
  client: ChatClient &
    ApprovalsClient &
    PlaybooksClient &
    AboutClient &
    ConnectorsClient &
    ConnectorToolsClient &
    ImportClient &
    AccountsClient &
    ChatsClient &
    TrashClient &
    MemoryClient &
    ScheduleClient &
    GoalsClient &
    MediaClient &
    PeopleClient &
    PrivacyClient &
    ProjectsClient &
    HelpersClient &
    WorkflowsClient &
    ImagesClient &
    StoredImagesClient &
    LibraryClient &
    FeedClient &
    IdeasClient &
    SetupClient &
    UpdateClient &
    SpendingClient &
    ContextClient &
    QuietClient &
    LoginsClient &
    PersonaClient;
  memory: ConversationMemory;
  /** Ends the app; `code` 75 asks the launcher to start it again (after an update). */
  onQuit: (code?: number) => void;
  /** Opens sign-in pages; tests pass a fake. */
  openUrl?: (url: string) => Promise<void>;
  /** Puts text on the clipboard; tests pass a fake. */
  copy?: Copy;
  version?: string;
  /** Where the gateway is, for the offline message. */
  gatewayUrl?: string;
  /** How often to check the gateway; tests make it short. */
  healthEveryMs?: number;
  /** A fresh chat (`enzo`), or the last one (`enzo --continue`) (#57). */
  start?: Start;
  /** Reads an image from the system clipboard (Ctrl+V); tests pass a fake. */
  readClipboard?: () => Promise<ClipboardImage | null>;
  /** How the terminal shows images in the transcript (R2-07); `off` shows where the file is. */
  showImages?: ImageProtocol;
  /** Where "Save a copy" puts Library files; tests pass a folder of their own. */
  downloads?: () => string;
  /** The guided setup (ADR 0048): `auto` until it was finished once, `now` (`enzo setup`). */
  setup?: "auto" | "now";
  /** Rings the terminal's bell; tests pass a fake. */
  bell?: () => void;
  /** Before restarting onto a new Enzo: hands this window's chat and unsent text to the next
   * app (ADR 0054). */
  onRestart?: (r: Restart) => void;
  /** Unsent text the app before an update handed over: back in the input. */
  draft?: string;
}) {
  const chat = useChat(client, memory, "cli", {
    start,
    ...(healthEveryMs ? { healthEveryMs } : {}),
  });
  const { state, resend, decide, chooseBrain, refreshBrains, newChat, openChat, stop, keep } = chat;
  const { sendOrQueue, takeBack, reorder } = chat;
  const [picked, setPicked] = useState<string | null>(null);
  const renderer = useRenderer();
  const { width, height } = useTerminalDimensions();
  const markdown = useMemo(() => markdownStyle(renderer.nativeScene), [renderer]);
  const scroll = useRef<ScrollBoxRenderable | null>(null);

  const [cards, setCards] = useState<Card[]>([]);
  const nextCard = useRef(0);
  // `google`: the prompt takes the user's Google client ID and secret (the client file works too),
  // then signs in with that access.
  const [login, setLogin] = useState<{
    provider: string;
    card: CardHandle;
    google?: GoogleAccess;
    /** The prompt takes the key for an MCP server the user is adding (ADR 0062). */
    connector?: ConnectorSpec;
    /** The prompt takes a secret for a command (a vault passphrase, a login's password). */
    secret?: { submit: (secret: string) => Promise<string | ErrorReply> };
    what?: string;
  } | null>(null);
  // The one-time sign-in card whose username and password are being typed (ADR 0093).
  const [signingIn, setSigningIn] = useState<string | null>(null);
  // Another assistant's answer, read into rows and waiting for the user's ticks (ADR 0064).
  const [importing, setImporting] = useState<{
    source: string;
    paste: string;
    rows: ImportRow[];
    picked: ReadonlySet<number>;
  } | null>(null);
  /** The sign-ins waiting for the browser: Esc cancels the newest. */
  const signingInNow = useRef<AbortController[]>([]);
  // A server shown and waiting for the user's yes; its key stays in a ref, never in state.
  const adding = useRef<{
    spec: ConnectorSpec;
    key: string | null;
    label: string;
    /** Its tools, shown over the yes/no so the user decides seeing them. */
    about: string;
    /** The tools shown as only reading: the only ones that may run unasked. */
    reads: string[];
  } | null>(null);
  const [picker, setPicker] = useState<PickerKind | "palette" | null>(null);
  // Text typed into a picker that was meant for the chat goes back to the input (#93).
  const [restore, setRestore] = useState<{ text: string } | null>(draft ? { text: draft } : null);
  // What the input holds right now (pastes put back), for the handoff before a restart.
  const typed = useRef<(() => string) | null>(null);
  const [sidebar, setSidebar] = useState<boolean | null>(null); // null: by terminal width
  const [details, setDetails] = useState(true);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  // The name the user gave Enzo (ADR 0081): the header and each reply's lead use it.
  const [name, setName] = useState(DEFAULT_NAME);
  // Past chats: the newest one for the opening screen's "continue" line, all of them for /chats.
  const [chats, setChats] = useState<ChatSummary[]>([]);
  // /forget: what Enzo remembers, and the one the user is being asked about.
  const [memories, setMemories] = useState<Remembered[]>([]);
  const [forgetting, setForgetting] = useState<Remembered | null>(null);
  // What /trash delete or /trash empty asks about: one chat, or the whole trash (chat null).
  const [erasing, setErasing] = useState<{
    chat: { id: string; title: string | null } | null;
    count: number;
  } | null>(null);
  // /cancel: the reminders to come, and the one the user is being asked about.
  const [reminders, setReminders] = useState<Scheduled[]>([]);
  const [cancelling, setCancelling] = useState<Scheduled | null>(null);
  // /privacy lift: the rules that hold here, and the one the user is being asked about.
  const [rules, setRules] = useState<PrivacyRule[]>([]);
  const [lifting, setLifting] = useState<PrivacyRule | null>(null);
  // /helpers: the helpers to open or stop.
  const [helpers, setHelpers] = useState<Helper[]>([]);
  // /running: helpers, runs and scheduled items as one list to stop or cancel from.
  const [runningLines, setRunningLines] = useState<RunningLine[]>([]);
  // Watches: the list to pick from, the one being cancelled, and the check shown before /enable.
  const [watchList, setWatchList] = useState<Watch[]>([]);
  const [unwatching, setUnwatching] = useState<Watch | null>(null);
  const [enabling, setEnabling] = useState<WatchCheck | null>(null);
  // Workflows: the runs to pick from, and the run whose steps are listed.
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [steps, setSteps] = useState<WorkflowRunDetail | null>(null);
  // /feed: what Enzo did on its own, and how much of it is new (the status bar says so).
  const [feedItems, setFeedItems] = useState<FeedItem[]>([]);
  const [unread, setUnread] = useState(0);
  // /library: what it holds (or what matched), the one picked, and the one being removed.
  const [libItems, setLibItems] = useState<LibraryItem[]>([]);
  const [libPicked, setLibPicked] = useState<LibraryItem | null>(null);
  const [ideas, setIdeas] = useState<Idea[]>([]);
  // /fork: where this chat can be forked, newest first (EZ-13).
  const [forks, setForks] = useState<ReturnType<typeof forkPoints>>([]);
  // /chats <words>: the chats that matched, best first (EZ-10).
  const [found, setFound] = useState<ChatSearch["results"]>([]);
  const [ideaPicked, setIdeaPicked] = useState<Idea | null>(null);
  const [libRemoving, setLibRemoving] = useState<LibraryItem | null>(null);
  const [deletingPlaybook, setDeletingPlaybook] = useState<string | null>(null);
  // A newer Enzo (ADR 0054): what the gateway found, and the release put off with /update later.
  const [update, setUpdate] = useState<UpdateStatus | null>(null);
  const [laterFor, setLaterFor] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  // The guided setup, over everything else while it runs; null: closed. `mac`: its Mac step.
  const [setupOpen, setSetupOpen] = useState<{ mac: boolean } | null>(null);
  const setupAsked = useRef(false);
  // Until the gateway says whether setup runs, the chat is not drawn: it would flash first.
  const [setupKnown, setSetupKnown] = useState(false);
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const approval = state.approvals[0];
  // A card answered elsewhere, or gone after a reload, takes its sign-in prompt with it, so the
  // app's own keys (ctrl+p, esc) don't stay blocked waiting for a form nobody can see.
  const approvalId = approval?.id;
  useEffect(() => {
    if (signingIn && approvalId !== signingIn) setSigningIn(null);
  }, [signingIn, approvalId]);
  // In a browser or computer task the user watches the app, not the chat: a card there rings
  // the terminal's bell once and stands out (#87).
  const inTask = state.browser !== null || state.computer !== null;
  const rung = useRef<string | null>(null);
  useEffect(() => {
    if (!approval || !inTask || rung.current === approval.id) return;
    rung.current = approval.id;
    bell();
  }, [approval, inTask, bell]);
  const showSidebar = sidebar ?? width >= SIDEBAR_AUTO_WIDTH;
  /** How wide the chat is, beside the sidebar and inside its margins. */
  const column = width - 4 - (showSidebar ? SIDEBAR_WIDTH : 0);

  const say = useCallback((text: string) => {
    setFlash(text);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 2500);
  }, []);
  useEffect(() => () => void (flashTimer.current && clearTimeout(flashTimer.current)), []);

  // What is new in the feed: read when the chat opens, when the gateway is back, and on each
  // live event (a reminder, a report, a helper's news).
  const loadUnread = useCallback(() => {
    client.feed().then(
      (f) => setUnread(f.unread),
      () => {},
    );
  }, [client]);

  // Reminders arrive while the app is open (spec §9.3): each shows in the chat on screen. The
  // stream ends when the gateway goes away; it is opened again, waiting longer each time.
  const { reminded, refresh } = chat;
  useEffect(() => {
    const stop = new AbortController();
    void (async () => {
      let wait = RETRY_MIN_MS;
      while (!stop.signal.aborted) {
        try {
          // Each time the stream opens again (Enzo restarted), the chat on screen catches up on
          // what it missed meanwhile: a helper that picked up again, or finished.
          for await (const event of client.events(stop.signal, () => void refresh())) {
            wait = RETRY_MIN_MS;
            reminded(event);
            if (event.kind !== "chat") loadUnread();
          }
        } catch {
          // the gateway is down or restarting: try again below
        }
        await pause(wait, stop.signal);
        wait = Math.min(wait * 2, RETRY_MAX_MS);
      }
    })();
    return () => stop.abort();
  }, [client, reminded, refresh, loadUnread]);

  // Accounts drive the status bar, the opening screen and completion: load them when the chat
  // opens, when the gateway is back, and whenever a command connects or disconnects one.
  const loadAccounts = useCallback(() => {
    client.connections().then(setConnections, () => {});
  }, [client]);
  const opened = state.status !== "connecting" && state.status !== "offline";
  useEffect(() => {
    if (opened && state.online) loadAccounts();
  }, [opened, state.online, loadAccounts]);
  useEffect(() => {
    if (opened && state.online)
      client.persona().then(
        (p) => setName(p.name),
        () => {},
      );
  }, [client, opened, state.online]);
  useEffect(() => {
    if (opened && state.online) loadUnread();
  }, [opened, state.online, loadUnread]);
  // Playbooks are commands too ("/weekly-review …", ADR 0060): read again after each reply, which
  // may have saved one.
  const [playbooks, setPlaybooks] = useState<Playbook[]>([]);
  useEffect(() => {
    if (opened && state.online && state.status === "ready")
      client.playbooks().then(
        (list) => setPlaybooks(list.playbooks),
        () => {},
      );
  }, [client, opened, state.online, state.status]);
  const sources = useMemo(
    () => ({ connections, brains: state.brains, playbooks }),
    [connections, state.brains, playbooks],
  );
  // A newer Enzo: asked when the chat opens, when the gateway is back, and every hour (the
  // gateway asks PyPI at most every 12 hours).
  const findFiles = useCallback((q: string) => client.findFiles(q), [client]);
  const loadUpdate = useCallback(() => {
    client.update().then(setUpdate, () => {});
  }, [client]);
  useEffect(() => {
    if (!(opened && state.online)) return;
    loadUpdate();
    const every = setInterval(loadUpdate, UPDATE_EVERY_MS);
    return () => clearInterval(every);
  }, [opened, state.online, loadUpdate]);

  /** /update (ADR 0054): install the release shown, wait for the gateway to come back on it,
   * then end with the code that makes the launcher start the app again on the new version. */
  const restart = () => {
    onRestart({ chat: state.conversationId, draft: typed.current?.() ?? "" });
    onQuit(RESTART_CODE);
  };
  const updateEnzo = async (later: boolean, card: CardHandle): Promise<Reply> => {
    if (update !== null && restartNeeded(update, version)) {
      if (later) {
        setLaterFor(update.current);
        return `Hidden until Enzo starts again. /update restarts on Enzo ${update.current}.`;
      }
      card.show(`Restarting on Enzo ${update.current}…`);
      restart();
      return null;
    }
    const found = await client.update();
    setUpdate(found);
    if (!found.available || found.latest === null) {
      return found.latest === null
        ? {
            text: "Couldn't check for a newer Enzo: you may be offline, or checks are turned off.",
            error: true,
          }
        : `Enzo ${found.current} is the newest release.`;
    }
    if (later) {
      setLaterFor(found.latest);
      return `Hidden until Enzo starts again. /update installs Enzo ${found.latest}.`;
    }
    if (!found.can_update) return found.how ?? "Run `enzo update`.";
    card.show(`Installing Enzo ${found.latest}… this can take a minute.`);
    const done = await client.applyUpdate(found.latest);
    if (!done.restarting) return `Nothing new was installed (still ${done.version}).`;
    card.show(`Enzo ${done.version} is installed. Restarting…`);
    const until = Date.now() + UPDATE_WAIT_MS;
    while (Date.now() < until) {
      await new Promise((resolve) => setTimeout(resolve, UPDATE_POLL_MS));
      const health = await client.health().catch(() => null);
      if (health?.version === done.version) {
        restart();
        return null;
      }
    }
    return {
      text: `Enzo ${done.version} was installed but did not start. Quit, then run enzo again.`,
      error: true,
    };
  };

  const loadChats = useCallback(() => {
    client.conversations(30).then(setChats, () => {});
  }, [client]);
  useEffect(() => {
    if (opened && state.online) loadChats();
  }, [opened, state.online, loadChats]);
  const lastChat = chats.find((c) => c.id !== state.conversationId);
  // The first `enzo` (and `enzo setup`) opens the guided setup once the gateway answers.
  useEffect(() => {
    if (!opened || !state.online || setupAsked.current) return;
    setupAsked.current = true;
    client
      .setup()
      .then(
        (s) => {
          if (setup === "now" || !s.done) setSetupOpen({ mac: s.mac });
        },
        () => {}, // an older gateway: the chat as before
      )
      .finally(() => setSetupKnown(true));
  }, [opened, state.online, client, setup]);
  const accountsChanged = useCallback(() => {
    loadAccounts();
    refreshBrains().catch(() => {});
  }, [loadAccounts, refreshBrains]);

  const cardFor = (command: string): CardHandle => {
    const id = nextCard.current++;
    const at = state.items.length;
    return {
      show(reply) {
        setCards((all) => {
          const card: Card = { id, at, command, reply };
          return all.some((c) => c.id === id)
            ? all.map((c) => (c.id === id ? card : c))
            : [...all, card];
        });
        scroll.current?.scrollTo(Number.POSITIVE_INFINITY);
      },
    };
  };

  const copyLast = async (what: "reply" | "code"): Promise<Reply> => {
    const reply = state.items.findLast((i) => i.role === "assistant")?.text;
    const text = reply && what === "code" ? lastCodeBlock(reply) : reply;
    if (!text) {
      return {
        text: what === "code" ? "No code block in Enzo's last reply." : "No reply to copy yet.",
        error: true,
      };
    }
    if (!(await copy(text))) return { text: "Could not reach the clipboard.", error: true };
    const lines = text.split("\n").length;
    return `Copied ${what === "code" ? "the last code block" : "the last reply"} (${lines} line${lines === 1 ? "" : "s"}).`;
  };

  /** Runs a sign-in that Esc can cancel while it waits for the browser. */
  const cancellable = async <T,>(signIn: (signal: AbortSignal) => Promise<T>): Promise<T> => {
    const stop = new AbortController();
    signingInNow.current.push(stop);
    try {
      return await signIn(stop.signal);
    } finally {
      signingInNow.current = signingInNow.current.filter((s) => s !== stop);
    }
  };
  /** What a sign-in that did not connect says: a cancel is no error. */
  const notSignedIn = (result: { text: string; cancelled?: true }): Reply =>
    result.cancelled ? result.text : { text: result.text, error: true };

  /** Sign in with Google; with no OAuth client yet, the hidden prompt asks for the user's own. */
  const googleSignIn = async (access: GoogleAccess, card: CardHandle): Promise<Reply> => {
    card.show("Opening your browser to sign in with Google…");
    const enzos = await usesEnzosGoogle(client);
    const result = await cancellable((signal) =>
      signInWithGoogle(client, {
        signal,
        access,
        open: openUrl,
        // The link gets its own line: a terminal must never wrap it into other words.
        waiting: (url) => card.show(googleWaiting(url, enzos)),
      }),
    );
    if (result.needsClient) {
      setLogin({ provider: "google", card, google: access });
      return result.text;
    }
    if (!result.ok) return notSignedIn(result);
    accountsChanged();
    return result.text;
  };

  /** An item from the last /library list, or from the Library now. */
  const findItem = async (id: number): Promise<LibraryItem | undefined> =>
    libItems.find((i) => i.id === id) ?? (await client.library()).items.find((i) => i.id === id);

  const contextFor = (card: CardHandle): CommandContext => ({
    client,
    current: state.brain,
    chatId: state.conversationId,
    chooseBrain,
    personaChanged: (p) => setName(p.name),
    newChat: async (options) => {
      await newChat(options);
      setCards([]);
    },
    temporary: state.temporary,
    keepChat: async () => {
      if (!(await keep())) return null; // the error shows in the chat
      loadChats();
      return "Kept: an ordinary chat now. Enzo remembers it like any other, and it is in /chats.";
    },
    startLogin: (provider) => setLogin({ provider, card }),
    askSecret: (what, submit) => setLogin({ provider: "", card, what, secret: { submit } }),
    signInWithGoogle: (access) => googleSignIn(access, card),
    signInWithTavily: async () => {
      card.show("Opening your browser to sign in with Tavily…");
      const result = await cancellable((signal) =>
        signInWithTavily(client, {
          signal,
          open: openUrl,
          waiting: (url) => card.show(finishWords("Tavily", url)),
        }),
      );
      if (!result.ok) return notSignedIn(result);
      accountsChanged();
      return result.text;
    },
    ownGoogleSetup: () => {
      setLogin({ provider: "google", card, google: "full" });
      return `Your own Google setup takes about 2 minutes, once. Follow the steps, then paste the client ID and secret below (the client file works too):\n${GOOGLE_SETUP_DOC}`;
    },
    signInWithGitHub: async (code = false) => {
      card.show("Starting GitHub sign-in…");
      const result = await cancellable((signal) =>
        signInWithGitHub(client, {
          signal,
          code: code || farFromBrowser(),
          open: openUrl,
          // Yield so the terminal draws the words before the browser opens.
          waiting: async ({ url, user_code, verification_url }) => {
            card.show(url ? gitHubWords(url) : codeWords(user_code, verification_url));
            await new Promise((r) => setTimeout(r, 20));
          },
          choosing: (message, url) => card.show(`${message}\n${url}`),
        }),
      );
      if (!result.ok) return notSignedIn(result);
      accountsChanged();
      return result.repositoriesUrl ? `${result.text}\n${result.repositoriesUrl}` : result.text;
    },
    signInWithChatGPT: async (newAccount) => {
      card.show("Opening your browser to sign in with ChatGPT…");
      const result = await cancellable((signal) =>
        signInWithChatGPT(client, {
          signal,
          newAccount,
          open: openUrl,
          waiting: (url) => card.show(finishWords("ChatGPT", url)),
        }),
      );
      if (!result.ok) return notSignedIn(result);
      accountsChanged();
      return result.usageUrl ? `${result.text}\nManage usage:\n${result.usageUrl}` : result.text;
    },
    pick: (kind) => {
      if (kind === "chats") loadChats();
      setPicker(kind);
    },
    openChat: async (id) => {
      await openChat(id);
      setCards([]);
    },
    renameChat: async (title) => {
      const id = state.conversationId;
      if (!id) return "Send a message first: a new chat is named after its first message.";
      const name = title.split(/\s+/).join(" ");
      await client.renameConversation(id, name);
      chat.renamed(name);
      loadChats();
      return `Renamed this chat “${name}”.`;
    },
    pickMemory: async () => {
      const { memories: all } = await client.memories();
      if (all.length === 0) return "Enzo remembers nothing yet, so there is nothing to forget.";
      setMemories(all);
      setPicker("memory");
      return null;
    },
    askForget: async (id) => {
      const known = memories.find((m) => m.id === id);
      const found = known ?? (await client.memories()).memories.find((m) => m.id === id);
      if (!found) return { text: `Enzo has no memory #${id}. /memory lists them.`, error: true };
      setForgetting(found);
      setPicker("forget");
      return null;
    },
    forgetMemory: async () => {
      const target = forgetting;
      if (!target) return null;
      setForgetting(null);
      await client.forgetMemory(target.id);
      return `Forgot “${memoryLine(target)}”.`;
    },
    keepMemory: () => setForgetting(null),
    askErase: (chat, count) => {
      setErasing({ chat, count });
      setPicker(chat ? "erase" : "emptytrash");
      return null;
    },
    eraseConfirmed: async () => {
      const target = erasing;
      if (!target) return null;
      setErasing(null);
      if (target.chat) {
        await client.deleteForever(target.chat.id);
        return `Deleted “${target.chat.title ?? "Untitled chat"}” forever.`;
      }
      const n = await client.emptyTrash();
      return `Deleted ${n} ${n === 1 ? "chat" : "chats"} forever. The trash is empty.`;
    },
    keepTrashed: () => setErasing(null),
    addConnector: async (spec, needsKey) => {
      if (spec.sign_in) return signInConnector(spec, card);
      if (needsKey) {
        setLogin({ provider: spec.name, card, connector: spec });
        return `Adding ${spec.name}. Paste its key below; it is never shown and goes only to the vault.`;
      }
      return previewConnector(spec, null, card);
    },
    signInAgainConnector: async (name) => {
      card.show(`Opening your browser to sign in to ${name} again…`);
      const result = await cancellable((signal) =>
        signInToConnector(client, () => client.signInAgainConnector(name), {
          signal,
          open: openUrl,
          waiting: (url) => card.show(signInWords(name, url)),
        }),
      );
      if (!result.ok) return notSignedIn(result);
      return connectorLine(await client.recheckConnector(name));
    },
    confirmConnector: async () => {
      const pending = adding.current;
      if (!pending) return null;
      adding.current = null;
      card.show(`Adding ${pending.label}…`);
      const added = await client.addConnector(pending.spec, pending.key, pending.reads);
      return `Added ${added.label}: ${toolsWord(added.tools.length)}. Ask Enzo to use it; anything that changes something asks you first. /connectors lists yours.`;
    },
    dropConnector: () => {
      const pending = adding.current;
      adding.current = null;
      const login = pending?.spec.login_id; // signed in for this only: that ends too
      if (login) void client.cancelConnectorSignIn(login).catch(() => {});
      return pending ? `Did not add ${pending.label}. Nothing was saved.` : null;
    },
    readImport: async (source, paste) => {
      card.show("Reading it…");
      const rows = await client.readImport(source, paste);
      if (rows.length === 0) return "No facts found in that paste: one fact per line works best.";
      const picked = new Set(rows.filter((r) => r.checked).map((r) => r.n));
      setImporting({ source, paste, rows, picked });
      setPicker("import");
      return `${rows.length} lines from ${source}. Nothing is saved until you say yes below.`;
    },
    tickImport: (rows, on) => {
      if (!importing)
        return { text: "No import to change: /memory import starts one.", error: true };
      const picked = new Set(importing.picked);
      const known = new Set(importing.rows.map((r) => r.n));
      const never = new Set(
        importing.rows
          .filter((r) => r.mark === "secret" || r.mark === "instruction")
          .map((r) => r.n),
      );
      const wrong = rows.filter((n) => !known.has(n) || (on && never.has(n)));
      for (const n of rows) {
        if (wrong.includes(n)) continue;
        if (on) picked.add(n);
        else picked.delete(n);
      }
      setImporting({ ...importing, picked });
      setPicker("import");
      return wrong.length
        ? { text: `Not changed: ${wrong.join(", ")} (no such row, or never saved).`, error: true }
        : null;
    },
    saveImport: async () => {
      const pending = importing;
      if (!pending) return null;
      setImporting(null);
      card.show("Saving…");
      const out = await client.saveImport(
        pending.source,
        pending.paste,
        [...pending.picked].sort((a, b) => a - b),
      );
      const skipped = out.skipped.length ? `\nNot saved: ${out.skipped.join("; ")}.` : "";
      return `${importedWords(out)} /memory shows them.${skipped}`;
    },
    dropImport: () => {
      const pending = importing;
      setImporting(null);
      return pending ? "Saved nothing from the import." : null;
    },
    pickRule: async () => {
      const all = await client.privacyRules(state.conversationId);
      if (all.length === 0) return "No privacy rules to lift.";
      setRules(all);
      setPicker("rules");
      return null;
    },
    askLift: async (id) => {
      const found =
        rules.find((r) => r.id === id) ??
        (await client.privacyRules(state.conversationId)).find((r) => r.id === id);
      if (!found) return { text: `There is no rule #${id}. /privacy lists them.`, error: true };
      setLifting(found);
      setPicker("lift");
      return null;
    },
    liftRule: async () => {
      const target = lifting;
      if (!target) return null;
      setLifting(null);
      await client.removePrivacyRule(target.id);
      return `Lifted the rule “${target.text}”.`;
    },
    keepRule: () => setLifting(null),
    pickReminder: async () => {
      const [all, watches] = await Promise.all([client.scheduled(), client.watches()]);
      if (all.length === 0 && watches.length === 0) return "Nothing scheduled to cancel.";
      setReminders(all);
      setWatchList(watches);
      setPicker("reminders");
      return null;
    },
    askCancelWatch: async (id) => {
      const found = (await client.watches()).find((w) => w.id === id);
      if (!found) {
        return { text: `There is no watch #${id}. /watches lists them.`, error: true };
      }
      setCancelling(null);
      setUnwatching(found);
      setPicker("cancel");
      return null;
    },
    pickWatch: async () => {
      const off = (await client.watches()).filter((w) => w.status !== "on");
      if (off.length === 0) {
        return "No watch is off. Ask Enzo to watch something, like “tell me when the kettle is under $40”.";
      }
      setWatchList(off);
      setPicker("watches");
      return null;
    },
    askEnable: async (id) => {
      const check = await client.checkWatch(id); // the dry run: what it reads right now
      setEnabling(check);
      setPicker("enable");
      return checkReply(check);
    },
    enableWatch: async () => {
      const check = enabling;
      if (!check) return null;
      setEnabling(null);
      const on = await client.enableWatch(check.watch.id, check.token);
      return `Watch #${on.id} is on: ${on.checks}. Unchanged checks stay silent; a change wakes Enzo.`;
    },
    keepWatchOff: () => setEnabling(null),
    askCancel: async (id) => {
      const found =
        reminders.find((r) => r.id === id) ?? (await client.scheduled()).find((r) => r.id === id);
      if (!found)
        return {
          text: `There is nothing scheduled with #${id}. /scheduled lists them.`,
          error: true,
        };
      setUnwatching(null);
      setCancelling(found);
      setPicker("cancel");
      return null;
    },
    cancelReminder: async () => {
      const watch = unwatching;
      if (watch) {
        setUnwatching(null);
        await client.cancelWatch(watch.id);
        return `Stopped watching “${watch.what}”.`;
      }
      const target = cancelling;
      if (!target) return null;
      setCancelling(null);
      await client.cancelScheduled(target.id);
      return `Cancelled “${target.text}”.`;
    },
    keepReminder: () => {
      setCancelling(null);
      setUnwatching(null);
    },
    pickHelper: async (stopping) => {
      const all = await client.helpers();
      const shown = stopping
        ? all.filter((h) => h.status === "working" || h.status === "waiting")
        : all;
      if (shown.length === 0) {
        return stopping
          ? "No helper is working now."
          : "No helpers yet. Ask Enzo for long work, like “research these 5 laptops and compare them”: a helper does it while you keep talking.";
      }
      setHelpers(shown);
      setPicker(stopping ? "stophelper" : "helpers");
      return null;
    },
    pickRunning: async () => {
      const [helpers, runs, scheduled] = await Promise.all([
        client.helpers(),
        client.workflowRuns(30),
        client.scheduled(),
      ]);
      const lines = runningNow({ helpers, runs, scheduled });
      if (lines.length === 0) return NOTHING_RUNNING;

      setRunningLines(lines);
      setPicker("running");
      return null;
    },
    startWorkflow: async (name, text) => {
      const here = state.conversationId;
      const run = await client.startWorkflow(name, { text, conversationId: here });
      // A fresh chat has no id yet: the run reports to a chat of its own, opened now.
      if (!here && run.conversation_id) {
        await openChat(run.conversation_id);
        setCards([]);
        return null;
      }
      return `Started “${run.title}” (run #${run.id}): ${run.steps} steps. Its result comes to this chat by itself; /runs shows its steps.`;
    },
    pickRun: async (stopping) => {
      const all = await client.workflowRuns(30);
      const shown = stopping
        ? all.filter((r) => r.status === "running" || r.status === "waiting")
        : all;
      if (shown.length === 0) {
        return stopping
          ? "No workflow is running now."
          : "No workflow runs yet. /workflows lists what Enzo can run, like comparing product pages.";
      }
      setRuns(shown);
      setPicker(stopping ? "stoprun" : "runs");
      return null;
    },
    pickFeed: async () => {
      const { items } = await client.feed();
      const [newest] = items;
      if (!newest) {
        return "Nothing yet. Reminders, scheduled reports, watches and helpers' results show up here.";
      }
      setFeedItems(items);
      setPicker("feed");
      const seen = await client.feedSeen(newest.at);
      setUnread(seen.unread);
      return null;
    },
    pickFork: async () => {
      const id = state.conversationId;
      if (!id) return "Send a message first: there is nothing to fork yet.";
      const points = forkPoints(await client.messages(id));
      if (points.length === 0) return "Nothing to fork yet: this chat has no message of yours.";
      setForks(points);
      setPicker("fork");
      return null;
    },
    searchChats: async (words) => {
      const search = await client.searchConversations(words);
      if (search.results.length === 0) {
        const how = search.by_meaning ? "" : " (searched by words only: search by meaning is off)";
        return `No chat matches “${words}”${how}. /chats lists them all.`;
      }
      setFound(search.results);
      setPicker("found");
      return null;
    },
    forkChat: async (turns) => {
      const id = state.conversationId;
      if (!id) return "Send a message first: there is nothing to fork yet.";
      const fork = await client.forkConversation(id, turns);
      await openChat(fork.id);
      setCards([]);
      loadChats();
      return `You're in the fork now: “${fork.title ?? "Untitled chat"}”. The original is unchanged in /chats.`;
    },
    exportChat: async () => {
      const id = state.conversationId;
      if (!id) return "Send a message first: there is nothing to export yet.";
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const file = await client.exportConversation(id, zone);
      const where = state.temporary
        ? "Not in /library: this chat is temporary."
        : "Also in /library.";
      return `▤ ${file.name} · ${fileSize(file.bytes)}\n  ${file.location}\n${where}`;
    },
    pickIdeas: async () => {
      const open = await client.ideas();
      if (open.length === 0) {
        return "No ideas yet. Say “idea: …” in any chat, or /ideas add <idea>. Enzo adds its own suggestions here too.";
      }
      setIdeas(open);
      setPicker("ideas");
      return null;
    },
    ideaItem: async (id) => {
      const found =
        ideas.find((i) => i.id === id) ?? (await client.ideas()).find((i) => i.id === id);
      if (!found) return { text: `There is no open idea #${id}.`, error: true };
      setIdeaPicked(found);
      setPicker("idea");
      return null;
    },
    startIdea: async (id) => {
      // Started only once its new chat exists: if that fails, the idea stays in /ideas.
      if ((await newChat()) === null) {
        return {
          text: "Couldn't open a new chat, so the idea stays in /ideas: try again.",
          error: true,
        };
      }
      const idea = await client.closeIdea(id, "started");
      setCards([]);
      setRestore({ text: idea.text }); // to read, change and send
      return null;
    },
    pickLibrary: async (words) => {
      const { items, folder, by_meaning } = await client.library(words);
      if (items.length === 0) {
        const how = by_meaning
          ? ""
          : " (searched by words only: search by meaning is off or not ready yet)";
        return words
          ? `Nothing in your Library matches “${words}”${how}.`
          : `Your Library is empty. Files Enzo makes for you land here (${folder}).`;
      }
      setLibItems(items);
      setPicker("library");
      return null;
    },
    libraryItem: async (id) => {
      const item = await findItem(id);
      if (!item) return { text: `There is no item #${id} in your Library.`, error: true };
      setLibPicked(item);
      setPicker("libitem");
      return null;
    },
    openLibraryItem: async (id) => {
      const item = await findItem(id);
      if (!item) return { text: `There is no item #${id} in your Library.`, error: true };
      try {
        await openCopy(client, item, openUrl);
        return `Opened “${item.title}”.`;
      } catch (e: unknown) {
        const where = await saveCopy(client, item, downloads());
        return {
          text: `Couldn't open it here (${e instanceof Error ? e.message : e}). Saved a copy instead:\n${where}`,
          error: true,
        };
      }
    },
    saveLibraryItem: async (id) => {
      const item = await findItem(id);
      if (!item) return { text: `There is no item #${id} in your Library.`, error: true };
      return `Saved a copy of “${item.title}”:\n${await saveCopy(client, item, downloads())}`;
    },
    askRemoveLibrary: async (id) => {
      const item = await findItem(id);
      if (!item) return { text: `There is no item #${id} in your Library.`, error: true };
      setLibRemoving(item);
      setPicker("libremove");
      return null;
    },
    removeLibraryItem: async () => {
      const item = libRemoving;
      if (!item) return null;
      setLibRemoving(null);
      await client.removeFromLibrary(item.id);
      return `Moved “${item.title}” to the trash. It can still be recovered from the .enzo/trash folder in your Enzo folder.`;
    },
    keepLibraryItem: () => setLibRemoving(null),
    askDeletePlaybook: async (name) => {
      const p = await client.playbook(name);
      if (p.source === "built-in") {
        return {
          text: `${name} is built in: it can't be deleted. /playbooks edit ${name} makes your own copy.`,
          error: true,
        };
      }
      setDeletingPlaybook(name);
      setPicker("playbookdelete");
      return null;
    },
    deletePlaybook: async () => {
      const name = deletingPlaybook;
      if (!name) return null;
      setDeletingPlaybook(null);
      await client.deletePlaybook(name);
      return `Deleted your playbook ${name}.`;
    },
    keepPlaybook: () => setDeletingPlaybook(null),
    pickStep: async (id) => {
      const run = await client.workflowRun(id);
      setSteps(run);
      setPicker("steps");
      return runReply(run); // every step in full under the list; Esc closes the list
    },
    deleteChat: async () => {
      const id = state.conversationId;
      if (!id) return "Nothing to delete: this chat has no messages yet.";
      const name = chatTitle(state, 40);
      await client.deleteConversation(id);
      await newChat();
      setCards([]);
      loadChats();
      // The fresh chat's opening screen shows; a card would hide it.
      say(`Moved “${name}” to the trash (bring it back with /trash)`);
      return null;
    },
    copy: copyLast,
    toggleSidebar: () => setSidebar(!showSidebar),
    setDetails: (on) => {
      const next = on ?? !details;
      setDetails(next);
      return next;
    },
    resend,
    accountsChanged,
    openSetup: async () => {
      const s = await client.setup();
      setSetupOpen({ mac: s.mac });
      return null;
    },
    updateEnzo: (later) => updateEnzo(later, card),
    quit: () => onQuit(),
  });

  const runLine = async (line: string) => {
    const card = cardFor(echoOf(line));
    const reply = await runCommand(line, contextFor(card));
    if (reply !== null) card.show(reply);
  };

  /** The user's own Google OAuth client: kept in the vault, then the sign-in goes on. */
  const saveGoogleClient = (file: string, access: GoogleAccess, card: CardHandle) => {
    setLogin(null);
    card.show("Saving your Google OAuth client…");
    void (async () => {
      try {
        await client.setGoogleClient(file);
      } catch (e: unknown) {
        card.show({ text: e instanceof Error ? e.message : String(e), error: true });
        return;
      }
      const reply = await googleSignIn(access, card);
      if (reply !== null) card.show(reply);
    })();
  };

  /** Connect and list a server the user is adding, then ask whether to add it (ADR 0062). */
  const previewConnector = async (
    spec: ConnectorSpec,
    key: string | null,
    card: CardHandle,
  ): Promise<Reply> => {
    card.show(`Connecting to ${spec.name} and listing its tools…`);
    const preview = await client.checkConnector(spec, key);
    const about = previewReply(preview);
    adding.current = { spec, key, label: preview.label, about, reads: readsOf(preview) };
    setPicker("connector");
    return about;
  };

  /** Sign in to a server the user is adding (ADR 0098), then show its tools like a key would. */
  const signInConnector = async (spec: ConnectorSpec, card: CardHandle): Promise<Reply> => {
    card.show(`Opening your browser to sign in to ${spec.name}…`);
    // A service Enzo offers is added once signed in (ADR 0120); any other shows its tools first.
    const offered = popular(spec.name)?.url === spec.url;
    const result = await cancellable((signal) =>
      signInToConnector(client, () => client.startConnectorSignIn(spec, { add: offered }), {
        signal,
        open: openUrl,
        waiting: (url) => card.show(signInWords(spec.name, url, tipFor(spec.url))),
      }),
    );
    if (!result.ok) return notSignedIn(result);
    if (result.added) return result.added.text;
    if (!result.preview) return { text: "The server did not list its tools.", error: true };
    const about = previewReply(result.preview);
    adding.current = {
      spec: { ...spec, login_id: result.loginId },
      key: null,
      label: result.preview.label,
      about,
      reads: readsOf(result.preview),
    };
    setPicker("connector");
    return about;
  };

  const saveKey = (provider: string, key: string, card: CardHandle) => {
    setLogin(null);
    card.show(`Checking your key with ${provider}…`);
    void (async () => {
      try {
        const out = await client.connect(provider, key);
        const text = `Connected ${provider}. The key is stored in the vault, never in chats or logs.`;
        // A key for OpenAI replaces a ChatGPT sign-in: say how ending that went (#47).
        const ended = out.replaced ? signedOut(provider, out.replaced) : null;
        if (ended && typeof ended === "object" && "text" in ended) {
          card.show({ text: `${text}\n${ended.text}`, error: true });
        } else {
          card.show(typeof ended === "string" ? `${text}\n${ended}` : text);
        }
        accountsChanged();
      } catch (e: unknown) {
        card.show({ text: e instanceof Error ? e.message : String(e), error: true });
      }
    })();
  };

  // What the transcript can show of the images attached in this run, by their gateway id.
  const known = useRef(new Map<string, KnownImage>()).current;
  const imageSupport = useMemo(
    () => ({
      protocol: showImages,
      known,
      load: async (path: string) => new Uint8Array(await (await client.file(path)).arrayBuffer()),
      kept: async (id: string) => new Uint8Array(await (await client.image(id)).arrayBuffer()),
    }),
    [showImages, known, client],
  );

  // Dragged files and clipboard images are kept by the gateway first, then go by id (#53).
  const images = useMemo<ImageAttacher>(
    () => ({
      file: async (path) => {
        const kept = await uploadFile((data, options) => client.uploadImage(data, options), path);
        known.set(kept.id, { path });
        return kept;
      },
      clipboard: async () => {
        const got = await readClipboard();
        if (!got) return null;
        const kept = await client.uploadImage(got.bytes, { source: "pasted", type: got.type });
        known.set(kept.id, { bytes: got.bytes });
        return kept;
      },
      // In a temporary chat (ADR 0065) the file is saved but never kept in the Library.
      document: (path) =>
        uploadDocument(
          (data, options) =>
            client.uploadDocument(data, { ...options, temporary: state.temporary }),
          path,
        ),
    }),
    [client, readClipboard, state.temporary, known],
  );

  const submit = (draft: MessageDraft, later = false): boolean => {
    const line = draftText(draft).trim();
    if (!line && draft.images.length === 0) return true;
    if (QUIT_WORDS.has(line.toLowerCase())) {
      onQuit();
      return true;
    }
    if (line.startsWith("/") && draft.images.length === 0 && !playbookRun(line, playbooks)) {
      void runLine(line);
      return true;
    }
    if (approval && state.status === "ready") {
      // The card is answered in words, and only with Enter: a message that starts with "y" can
      // never approve by accident. Anything else is a new message, and the card is closed as not
      // approved (#55).
      const answer = APPROVAL_WORDS[line.toLowerCase()];
      // A one-time sign-in card is approved with a username and password, never a bare yes.
      if (answer === true && approval.login) {
        setSigningIn(approval.id);
        return true;
      }
      if (answer !== undefined) {
        void decide(approval.id, answer);
        return true;
      }
      if (SESSION_WORDS.has(line.toLowerCase())) {
        const choice = sessionChoice(approval);
        if (choice.enabled) void decide(approval.id, true, true);
        else
          say(
            `Not for this session: this always asks (${approval.alwaysAsks ?? "every time"}). y approves once, n declines.`,
          );
        return true;
      }
    }
    if (state.status !== "streaming") scroll.current?.scrollTo(Number.POSITIVE_INFINITY);
    sendOrQueue(draft, { later });
    return true;
  };

  // Keys for the whole app. The input, the slash popup and dialogs see each key first and
  // mark the ones they used, so a key does one thing only.
  const latest = useRef({
    approval,
    state,
    stop,
    decide,
    login,
    signingIn,
    picker,
    setupOpen,
  });
  latest.current = { approval, state, stop, decide, login, signingIn, picker, setupOpen };
  useKeyboard((key) => {
    const now = latest.current;
    if (key.ctrl && key.name === "d") {
      key.preventDefault();
      return onQuit();
    }
    if (key.ctrl && key.name === "c" && (now.picker || now.setupOpen)) {
      // Ctrl+C closes a list, and quits from setup the way Ctrl+D does (#418). Decided once every
      // handler has seen the key: a box inside them that used it (a hidden key prompt) wins.
      setTimeout(() => {
        if (key.defaultPrevented) return;
        if (latest.current.picker) setPicker(null);
        else onQuit();
      }, 0);
      return;
    }
    if (key.defaultPrevented || now.login || now.signingIn || now.picker || now.setupOpen) return;
    if (key.ctrl && key.name === "p") {
      key.preventDefault();
      return setPicker("palette");
    }
    if (key.ctrl && key.name === "r") {
      // Past chats, like Claude Code's /resume (#38).
      key.preventDefault();
      loadChats();
      return setPicker("chats");
    }
    if (key.ctrl && key.name === "c") {
      const selected = renderer.getSelection()?.getSelectedText();
      if (selected) {
        key.preventDefault();
        return void copySelection(selected);
      }
      // The box clears itself when it holds text. Its handler can run after this one (the box is
      // drawn again once the first message is sent), so quit only once every handler has seen
      // the key and none used it (#417).
      setTimeout(() => {
        if (!key.defaultPrevented) onQuit();
      }, 0);
      return;
    }
    if (key.name === "escape") {
      const signingInTo = signingInNow.current.at(-1);
      if (signingInTo) return signingInTo.abort(); // its card says so
      // Esc also closes a browser or computer task that waits for an answer, when no reply runs.
      const idle = now.state.status !== "streaming";
      const waiting = idle && (now.state.browser !== null || now.state.computer !== null);
      const closed =
        now.state.computer !== null ? "Stopped using your computer" : "Closed the browser";
      const what = waiting
        ? closed
        : now.state.waiting.length > 0
          ? "Stopping Enzo and its helpers… what waits goes next"
          : "Stopping the reply…";
      void now.stop().then((stopping) => {
        if (stopping) say(what);
      });
      return;
    }
    if (key.name === "pageup" || key.name === "pagedown") {
      const page = Math.max(1, Math.floor((scroll.current?.height ?? 10) / 2));
      scroll.current?.scrollBy(key.name === "pageup" ? -page : page);
      return;
    }
  });

  const copySelection = async (text: string) => {
    say((await copy(text)) ? "Copied to clipboard" : "Could not reach the clipboard");
  };

  const choices = (kind: PickerKind | "palette"): Choice[] => {
    if (kind === "palette") return PALETTE;
    if (kind === "library") return libraryChoices(libItems);
    if (kind === "feed") {
      // The words come first; the chat's name gets what they leave (at least 16 letters, so it
      // still says which chat), and when it came always stays on the line.
      const cut = (text: string, room: number) =>
        text.length > room ? `${text.slice(0, room - 1)}…` : text;
      return feedItems.map((item, i) => {
        const line = Math.min(76, width - 4) - 9; // the frame, the dot
        const when = ` · ${ago(item.at)}`;
        const words = feedText(item);
        const title = item.chat_title ?? "Untitled chat";
        const frame = ` · ${feedPlace({ ...item, chat_title: "" })}`.length; // ` · in “”`
        const name = cut(title, Math.max(16, line - when.length - frame - words.length));
        const where = ` · ${feedPlace({ ...item, chat_title: name })}${when}`;
        const room = Math.max(12, line - where.length);
        return {
          label: `${item.new ? "● " : "  "}${cut(words, room)}${where}`,
          value: `/open ${item.conversation_id}`,
          key: String(i),
          search: `${words} ${title}`, // the filter finds what the cuts left out
        };
      });
    }
    if (kind === "found") {
      // Best match first; the line that matched says why it is here.
      return found.map((c) => ({
        label: c.title ?? "Untitled chat",
        description: `${ago(c.when)} · ${c.line}${c.id === state.conversationId ? " · open now" : ""}`,
        value: `/open ${c.id}`,
      }));
    }
    if (kind === "fork") {
      // The newest first: forking from it copies the whole chat.
      const room = Math.max(12, Math.min(76, width - 4) - 4);
      return forks.map((f, i) => ({
        label: f.text.length > room ? `${f.text.slice(0, room - 1)}…` : f.text,
        ...(i === 0 ? { description: "the whole chat" } : {}),
        value: `/fork ${f.turns}`,
      }));
    }
    if (kind === "ideas") {
      // The idea gets the whole width, cut so whose it is stays on the line; Enzo's says why
      // once picked.
      return ideas.map((i) => {
        const whose =
          i.source === "enzo" ? " · Enzo's suggestion" : ` · yours, ${ago(i.created_at)}`;
        const room = Math.max(12, Math.min(76, width - 4) - 9 - whose.length);
        const words = i.text.length > room ? `${i.text.slice(0, room - 1)}…` : i.text;
        return { label: `${words}${whose}`, value: `/idea ${i.id}` };
      });
    }
    if (kind === "idea") {
      if (!ideaPicked) return [];
      return [
        {
          label: "Start it: a new chat with it in the message box",
          value: `/ideastart ${ideaPicked.id}`,
        },
        { label: "Dismiss it", value: `/ideadrop ${ideaPicked.id}` },
      ];
    }
    if (kind === "libitem") return libPicked ? itemChoices(libPicked) : [];
    if (kind === "playbookdelete") {
      // Keeping it is first: a stray Enter never deletes anything.
      return [
        { label: "No, keep it", value: "/playbooks delete keep" },
        {
          label: `Yes, delete your playbook ${deletingPlaybook ?? ""}`,
          value: "/playbooks delete confirm",
        },
      ];
    }
    if (kind === "libremove") {
      // Keeping it is first: a stray Enter never removes anything.
      const what = libRemoving?.title ?? "";
      return [
        { label: "No, keep it", value: "/libremove keep" },
        {
          label: `Yes, move “${what.length > 40 ? `${what.slice(0, 39)}…` : what}” to the trash`,
          value: "/libremove confirm",
        },
      ];
    }
    if (kind === "chats") {
      return chats.map((c) => ({
        label: c.pinned ? `★ ${c.title ?? "Main chat"}` : (c.title ?? "Untitled chat"),
        description: `${c.pinned ? "main chat · " : ""}${ago(c.last_active)} · ${c.messages} message${c.messages === 1 ? "" : "s"}${c.id === state.conversationId ? " · open now" : ""}`,
        value: `/open ${c.id}`,
      }));
    }
    if (kind === "memory") {
      // The memory itself gets the whole width; /memory shows where each came from.
      return memories.map((m) => ({ label: memoryLine(m), value: `/forget ${m.id}` }));
    }
    if (kind === "rules") {
      return rules.map((r) => ({ label: ruleLine(r), value: `/privacy ${r.id}` }));
    }
    if (kind === "lift") {
      // Keeping it is first: a stray Enter never lifts a rule.
      const what = lifting ? lifting.text : "";
      return [
        { label: "No, keep it", value: "/privacy keep" },
        {
          label: `Yes, lift “${what.length > 40 ? `${what.slice(0, 39)}…` : what}”`,
          value: "/privacy confirm",
        },
      ];
    }
    if (kind === "helpers" || kind === "stophelper") {
      return helpers.map((h) => ({
        label: `#${h.id} ${h.title}`,
        description: helperLine(h),
        value: kind === "stophelper" ? `/stophelper ${h.id}` : `/open ${h.chat_id ?? ""}`,
        ...(h.status === "working" || h.status === "waiting" ? {} : { muted: true }),
      }));
    }
    if (kind === "running") {
      // Stop and Cancel are the commands each kind already has: a scheduled item still asks first.
      const command = { helper: "/stophelper", run: "/stoprun", scheduled: "/cancel" } as const;
      return runningLines.map((l) => ({
        label: `${l.action} #${l.id} ${l.title}`,
        description: l.detail,
        value: `${command[l.kind]} ${l.id}`,
      }));
    }
    if (kind === "runs" || kind === "stoprun") {
      return runs.map((r) => ({
        label: `#${r.id} ${r.title}`,
        description: workflowRunLine(r),
        value: kind === "stoprun" ? `/stoprun ${r.id}` : `/runsteps ${r.id}`,
        ...(r.status === "running" || r.status === "waiting" ? {} : { muted: true }),
      }));
    }
    if (kind === "steps") {
      // Each step opens its own chat: its brief, what it did, and its report.
      return (steps?.step_runs ?? []).map((st) => ({
        label: `${steps ? stepNumber(steps, st) : st.index + 1}. ${st.title}`,
        description: stepLine(st),
        value: st.chat_id ? `/open ${st.chat_id}` : "/runs",
        ...(st.status === "pending" || st.status === "skipped" ? { muted: true } : {}),
      }));
    }
    if (kind === "reminders") {
      return [
        ...reminders.map((r) => ({ label: scheduledLine(r), value: `/cancel ${r.id}` })),
        ...watchList.map((w) => ({ label: `Watch: ${w.what}`, value: `/cancel w${w.id}` })),
      ];
    }
    if (kind === "watches") {
      return watchList.map((w) => ({ label: watchLine(w), value: `/enable ${w.id}` }));
    }
    if (kind === "enable") {
      // Keeping it off is first: a stray Enter never turns anything on. The dry run is on the
      // choice itself: the list covers the card that showed it (spec §9.4: inspect, then enable).
      const reads = enabling ? enabling.reads : "";
      return [
        { label: "No, keep it off", value: "/enable keep" },
        {
          label: `Yes, turn it on: it reads “${reads.length > 40 ? `${reads.slice(0, 39)}…` : reads}” now`,
          value: "/enable confirm",
        },
      ];
    }
    if (kind === "cancel") {
      // Keeping it is first: a stray Enter never cancels anything.
      const what = unwatching ? `watching ${unwatching.what}` : cancelling ? cancelling.text : "";
      return [
        { label: "No, keep it", value: "/cancel keep" },
        {
          label: `Yes, cancel “${what.length > 40 ? `${what.slice(0, 39)}…` : what}”`,
          value: "/cancel confirm",
        },
      ];
    }
    if (kind === "import") {
      // Saving nothing is first: a stray Enter never saves.
      const n = importing?.picked.size ?? 0;
      return [
        { label: "No, save nothing", value: "/memory import cancel" },
        { label: `Yes, save the ${n} ticked`, value: "/memory import confirm" },
      ];
    }
    if (kind === "connector") {
      // Not adding it is first: a stray Enter never adds a server.
      return [
        { label: "No, don't add it", value: "/connectors cancel" },
        { label: `Yes, add ${adding.current?.label ?? "it"}`, value: "/connectors confirm" },
      ];
    }
    if (kind === "forget") {
      // Keeping it is first: a stray Enter never forgets anything.
      const what = forgetting ? memoryLine(forgetting) : "";
      return [
        { label: "No, keep it", value: "/forget keep" },
        {
          label: `Yes, forget “${what.length > 40 ? `${what.slice(0, 39)}…` : what}”`,
          value: "/forget confirm",
        },
      ];
    }
    if (kind === "erase" || kind === "emptytrash") {
      // Keeping it is first: a stray Enter never deletes anything for good.
      const title = erasing?.chat?.title ?? "Untitled chat";
      const n = erasing?.count ?? 0;
      const yes =
        kind === "erase"
          ? `Yes, delete “${title.length > 40 ? `${title.slice(0, 39)}…` : title}” forever`
          : `Yes, delete all ${n} ${n === 1 ? "chat" : "chats"} forever`;
      return [
        { label: kind === "erase" ? "No, keep it" : "No, keep them", value: "/trash keep" },
        { label: yes, value: "/trash confirm" },
      ];
    }
    if (kind === "delete") {
      // Keeping it is first: a stray Enter never deletes anything.
      return [
        { label: "No, keep it", value: "/delete keep" },
        { label: `Yes, move “${chatTitle(state, 30)}” to the trash`, value: "/delete confirm" },
      ];
    }
    return suggest(`/${kind} `, sources).map((s) => {
      const brain = state.brains.find((b) => b.name === s.label);
      return {
        label: s.label,
        description: s.description,
        value: s.value,
        ...(kind === "model" ? { group: brain ? `${brain.tier} models` : "Routing" } : {}),
        ...(brain && !brain.available ? { muted: true } : {}),
      };
    });
  };

  const offline = !state.online || state.status === "offline";
  // The setup covers the chat; so does a blank screen until the gateway says whether it runs
  // (the chat would flash first).
  const covered = setupOpen !== null || (!setupKnown && !offline);
  const host = gatewayUrl.replace(/^https?:\/\//, "").replace(/\/+$/, "");
  // A refused token is not an outage: waiting won't fix it, so say what will.
  const banner = !offline ? null : state.refused ? (
    <box flexDirection="column" paddingLeft={3} paddingTop={1} flexShrink={0}>
      <text fg={COLOR.error}>Enzo at {host} answered but refused this app's token.</text>
      <text fg={COLOR.dim}>
        Quit (ctrl+d) and start it with enzo, which passes the right token.
      </text>
    </box>
  ) : (
    <box flexDirection="column" paddingLeft={3} paddingTop={1} flexShrink={0}>
      <text fg={COLOR.error}>Can't reach Enzo at {host}. Retrying every few seconds…</text>
      <text fg={COLOR.dim}>If it stays down, quit (ctrl+d) and run enzo again.</text>
    </box>
  );

  const history = state.items.filter((i) => i.role === "user").map((i) => i.text);
  const busy = state.status === "streaming";
  const signIn = signingIn && approval?.id === signingIn ? approval : null;
  const prompt = signIn ? (
    <SignInPrompt
      site={signIn.login?.site ?? null}
      usernameHint={signIn.login?.usernameHint ?? null}
      onSubmit={(typed) => {
        setSigningIn(null);
        void decide(signIn.id, true, false, typed);
      }}
      onCancel={() => {
        setSigningIn(null);
        say("Sign-in not sent. The card is still open: y to type it again, n to decline.");
      }}
    />
  ) : login ? (
    <KeyPrompt
      provider={login.provider}
      {...(login.google ? { what: "client ID + secret" } : {})}
      {...(login.provider === "github" && !login.connector ? { what: "GitHub token" } : {})}
      {...(login.connector ? { what: `key for ${login.connector.name}` } : {})}
      {...(login.secret ? { what: login.what, exact: true } : {})}
      onSubmit={(key) => {
        const access = login.google;
        const secret = login.secret;
        if (secret) {
          setLogin(null);
          login.card.show("Checking…");
          void secret.submit(key).then((r) => login.card.show(r));
          return;
        }
        const spec = login.connector;
        if (spec) {
          setLogin(null);
          void previewConnector(spec, key, login.card).then(
            (r) => r !== null && login.card.show(r),
            (e: unknown) => login.card.show({ text: reasonOf(e), error: true }),
          );
        } else if (access) saveGoogleClient(key, access, login.card);
        else saveKey(login.provider, key, login.card);
      }}
      onCancel={() => {
        login.card.show("Login cancelled. Nothing was saved.");
        setLogin(null);
      }}
    />
  ) : (
    <Prompt
      // Typing always works, also while a card waits for an answer (#55).
      focused={!picker && !covered}
      placeholder={
        approval
          ? approval.login
            ? "y to sign in · n declines · or type a new message"
            : sessionChoice(approval).enabled
              ? "y approves once · s for this session · n declines · or type a new message"
              : "y approves once · n declines · or type a new message"
          : busy
            ? "Enzo is working… (esc stops it)"
            : "Message Enzo, / for commands, @ for files"
      }
      history={history}
      sources={sources}
      findFiles={findFiles}
      onSubmit={submit}
      images={images}
      canSee={canSeeImages(state)}
      onNotice={(text) => say(text)}
      restore={restore}
      onRestored={() => setRestore(null)}
      typed={typed}
      working={busy}
      columns={column}
      waiting={{
        items: state.waiting,
        picked,
        pick: setPicked,
        edit: takeBack,
        remove: (id) => void takeBack(id),
        move: (id, by) => {
          const ids = state.waiting.map((w) => w.id);
          const to = ids.indexOf(id) + by;
          if (to < 0 || to >= ids.length) return;
          const rest = ids.filter((i) => i !== id);
          void reorder([...rest.slice(0, to), id, ...rest.slice(to)]);
        },
      }}
    />
  );

  // `enzo --continue` waits for its chat instead of drawing the opening screen first (#57).
  const empty =
    !(start === "last" && state.status === "connecting") &&
    state.items.length === 0 &&
    !state.draft &&
    cards.length === 0 &&
    !approval &&
    state.status !== "streaming";
  const running = state.items.some((i) => i.status === "running");

  const transcript: ReactNode[] = [];
  const cardsAt = (i: number) =>
    cards.filter((c) => (i < 0 ? c.at >= state.items.length : c.at === i));
  state.items.forEach((item, i) => {
    for (const card of cardsAt(i))
      transcript.push(<CommandCard key={`card-${card.id}`} card={card} />);
    // Enzo's side of each turn starts with its name; steps and words hang under it.
    const previous = state.items[i - 1];
    // A message that never went out gets no reply header: nothing answered it.
    if (
      item.role !== "user" &&
      (previous === undefined || (previous.role === "user" && !previous.unsent))
    ) {
      // biome-ignore lint/suspicious/noArrayIndexKey: the transcript only ever appends
      transcript.push(<EnzoHeader key={`lead-${i}`} name={name} />);
    }
    // biome-ignore lint/suspicious/noArrayIndexKey: the transcript only ever appends
    transcript.push(<Item key={`item-${i}`} item={item} markdown={markdown} details={details} />);
  });
  for (const card of cardsAt(-1))
    transcript.push(<CommandCard key={`card-${card.id}`} card={card} />);
  const waiting = busy && state.items.at(-1)?.role === "user";
  const upLine = updateLine(update, version, laterFor);

  return (
    <ImagesContext.Provider value={imageSupport}>
      {setupOpen ? (
        <box flexDirection="column" width="100%" height="100%">
          <Setup
            client={client}
            mac={setupOpen.mac}
            openUrl={openUrl}
            onDone={() => {
              setSetupOpen(null);
              accountsChanged();
            }}
          />
        </box>
      ) : null}
      {/* The chat stays mounted under the setup (hidden): its key handlers keep their order. */}
      {/* biome-ignore lint/a11y/noStaticElementInteractions: a terminal box, not a DOM element */}
      <box
        visible={!covered}
        flexDirection="column"
        width="100%"
        height="100%"
        onMouseUp={() => {
          // Selecting text with the mouse copies it (#35).
          const selected = renderer.getSelection()?.getSelectedText();
          if (selected) void copySelection(selected);
        }}
      >
        {upLine ? (
          <UpdateLine words={upLine} width={width} onClick={() => void runLine("/update")} />
        ) : null}
        {empty ? null : <Header state={state} width={width} name={name} />}
        <box flexDirection="row" flexGrow={1} minHeight={0}>
          <box
            flexDirection="column"
            flexGrow={1}
            minWidth={0}
            paddingLeft={2}
            paddingRight={2}
            paddingBottom={1}
          >
            {empty ? (
              <Home
                state={state}
                connections={connections}
                lastChat={lastChat ?? null}
                version={version}
                width={width}
                height={height}
                prompt={
                  <>
                    {state.temporary ? <TemporarySign /> : null}
                    {banner}
                    {/* A chat with no messages yet still says what went wrong (a /open that failed). */}
                    {state.error ? (
                      <box paddingLeft={3} flexShrink={0}>
                        <text fg={COLOR.error}>{state.error}</text>
                      </box>
                    ) : null}
                    {prompt}
                  </>
                }
              />
            ) : (
              <>
                <scrollbox ref={scroll} flexGrow={1} stickyScroll stickyStart="bottom">
                  {transcript}
                  {waiting ? <EnzoHeader name={name} /> : null}
                  {state.draft ? (
                    <ReplyBlock
                      item={{ role: "assistant", text: state.draft }}
                      markdown={markdown}
                      details={false}
                      streaming
                    />
                  ) : null}
                  {busy && !state.draft && !running ? <Thinking /> : null}
                  {state.error ? (
                    <box paddingLeft={3} marginTop={1}>
                      <text fg={COLOR.error}>{state.error}</text>
                    </box>
                  ) : null}
                  <box height={1} />
                </scrollbox>
                {approval ? <ApprovalCard approval={approval} urgent={inTask} /> : null}
                {state.browser ? <BrowserSign site={state.browser} /> : null}
                {state.computer ? <ComputerSign app={state.computer} /> : null}
                {state.temporary ? <TemporarySign /> : null}
                {state.waiting.length > 0 ? (
                  <Waiting items={state.waiting} picked={picked} streaming={busy} width={column} />
                ) : null}
                {banner}
                <box height={1} />
                {prompt}
              </>
            )}
          </box>
          {showSidebar && !empty ? <Sidebar state={state} connections={connections} /> : null}
        </box>
        <StatusBar
          state={state}
          connections={connections}
          width={width}
          flash={flash}
          unread={unread}
        />
        {picker ? (
          <Picker
            // A new list starts fresh: nothing typed into the last one carries over.
            key={picker}
            title={PICKER_TITLE[picker]}
            // The idea whole (its list row may be cut), and why Enzo suggests it.
            about={
              picker === "connector"
                ? adding.current?.about
                : picker === "import" && importing
                  ? importCard(importing.rows, importing.picked)
                  : picker === "idea" && ideaPicked
                    ? [ideaPicked.text, ideaPicked.why && `Why: ${ideaPicked.why}`]
                        .filter(Boolean)
                        .join("\n")
                    : undefined
            }
            choices={choices(picker)}
            onClose={() => {
              setPicker(null);
              setErasing(null); // closed without an answer is a no: a later typed yes does nothing
            }}
            onLeave={(typed) => {
              setPicker(null);
              setRestore({ text: typed });
            }}
            onPick={(choice) => {
              setPicker(null);
              void runLine(choice.value);
            }}
          />
        ) : null}
      </box>
    </ImagesContext.Provider>
  );
}
