import {
  type AboutClient,
  type AccountsClient,
  type ApprovalsClient,
  atWord,
  browserSign,
  CHATGPT_USAGE_URL,
  type ChatClient,
  type ChatItem,
  type ChatsClient,
  type ConnectorsClient,
  type ContextClient,
  type ConversationMemory,
  canSeeImages,
  chooseFile,
  computerSign,
  DOCUMENT_EXTENSIONS,
  editReferences,
  type FeedClient,
  type FileReference,
  type FilesClient,
  fallbackWords,
  formatCost,
  type GoalsClient,
  type IdeasClient,
  type ImagesClient,
  type ImportClient,
  isDocument,
  JOINED,
  type LibraryClient,
  type LoginsClient,
  type MediaClient,
  type MemoryClient,
  type Outbox,
  type PersonaClient,
  type PlaybooksClient,
  type ProjectsClient,
  type QuietClient,
  type RunningClient,
  reasonOf,
  type SpendingClient,
  TEMPORARY_SIGN,
  type TrashClient,
  uncheckedWords,
  useChat,
  userText,
} from "@enzo/chat";
import {
  type DeliveredFile,
  type FoundFile,
  type GatewayClient,
  GatewayError,
  type HomeOpens,
  type ImageSource,
  type Playbook,
  type UploadedImage,
} from "@enzo/sdk";
import {
  type ClipboardEvent,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { About } from "./About.tsx";
import { Accounts } from "./Accounts.tsx";
import { AppearancePanel, useAppearance } from "./Appearance.tsx";
import { ApprovalCard } from "./Approval.tsx";
import { Cards } from "./Cards.tsx";
import { ChatMenu } from "./ChatMenu.tsx";
import { Connectors } from "./Connectors.tsx";
import { ContextMeter } from "./ContextMeter.tsx";
import { type ControlClient, TakeControl } from "./Control.tsx";
import {
  clearUnsent,
  forgetAll,
  keepUnsent,
  loadDraft,
  peekUnsent,
  prune,
  received,
  type SavedDraft,
  saveDraft,
} from "./draftStore.ts";
import { Feedback } from "./Feedback.tsx";
import { Files, saveFile } from "./Files.tsx";
import { FirstRun, SignedOut } from "./FirstRun.tsx";
import { Fork } from "./Fork.tsx";
import { HomeBoard, type HomeBoardClient, useCardStates } from "./HomeBoard.tsx";
import { ImportMemories, RememberedList, SensitiveTopics } from "./Import.tsx";
import { LensButton, type LensClient, LensFrame, useLens } from "./Lens.tsx";
import { Logins } from "./Logins.tsx";
import { Media } from "./Media.tsx";
import { ModelPicker } from "./ModelPicker.tsx";
import { PanelPreview, type PreviewClient } from "./PanelPreview.tsx";
import { PersonaPanel } from "./PersonaPanel.tsx";
import { Phone } from "./Phone.tsx";
import { ProjectsPage } from "./Places.tsx";
import { Playbooks } from "./Playbooks.tsx";
import { Projects } from "./Projects.tsx";
import { Quiet } from "./Quiet.tsx";
import { ScheduledTasks, type ScheduledTasksClient } from "./ScheduledTasks.tsx";
import { SearchOverlay, useSearchShortcut } from "./Search.tsx";
import { AboutEnzo, Settings, type SettingsSection } from "./Settings.tsx";
import { Clock, Controls, hashOf, Icon, type PlaceName, parseHash, useHash } from "./Shell.tsx";
import { SignedIn, type SignedInClient } from "./SignedIn.tsx";
import { ConnectHere, ConnectModel } from "./SignIn.tsx";
import { Sky } from "./Sky.tsx";
import { Sources } from "./Sources.tsx";
import { Spending } from "./Spending.tsx";
import {
  Bubble,
  copyText,
  FOLD_STEPS,
  type MenuTarget,
  MessageMenu,
  NeedsYou,
  Reader,
  ReplyBody,
  StepPill,
  splitQuote,
  withQuote,
} from "./Thread.tsx";
import { DeletedChats } from "./Trash.tsx";
import { takeHandoff, UpdateCard, type UpdateClient, useUpdate } from "./Update.tsx";
import { Used } from "./Used.tsx";
import { VoiceButton, type VoiceClient } from "./Voice.tsx";
import { Waiting } from "./Waiting.tsx";
import {
  CHATS_MOST,
  CHATS_PAGE,
  type ChatActions,
  useChats,
  useMedia,
  useWide,
} from "./Workbench.tsx";

const KEY = "enzo.conversation";
/** Room for the long hints in the message box: from here up they fit on one line. */
const ROOMY = "(min-width: 600px)";

/** Browser storage can throw (private mode, blocked site data): never fatal. */
const browserMemory: ConversationMemory = {
  get() {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  set(id) {
    try {
      localStorage.setItem(KEY, id);
    } catch {
      // the next visit starts a new conversation
    }
  },
};

/** First run (new look §6): three short Enzo bubbles over the sky. Shown, never saved or sent. */
const WELCOME = [
  "Hi, I'm Enzo.",
  "I can search and read the web, remember what matters to you, keep your files and run things on a schedule.",
] as const;
const NEEDS_MODEL =
  "First I need a model account to think with. Your ChatGPT plan works, no key needed.";
const NEEDS_GOOGLE = "Next, sign in to Google so I can see your mail and calendar.";

/** Things a personal agent can do today, to start from. Each fills the composer; a label that
 * ends in "…" leaves the ask for the user to finish (which article, which repository). */
const SUGGESTIONS: readonly { label: string; fill: string }[] = [
  { label: "What's in the news today?", fill: "What's in the news today?" },
  { label: "Summarize an article…", fill: "Summarize this article: " },
  {
    label: "Make a file plan.md with my to-do list",
    fill: "Make a file plan.md with my to-do list",
  },
  { label: "List my open pull requests in…", fill: "List my open pull requests in " },
];

/** What the message box suggests in an empty chat, one every few seconds. */
const EXAMPLES = [
  "Message Enzo: what's in the news today?",
  "Message Enzo: make a file plan.md with my to-do list",
  "Message Enzo: summarize an article for me",
] as const;
const EXAMPLE_MS = 4000;

/** An image in the composer: a preview of the file, and the gateway's id once it is kept. */
interface Attached {
  key: number;
  name: string;
  preview: string | null;
  image: UploadedImage | null;
}

/** A document in the composer: its name, and where the gateway saved it once it has. */
interface Dropped {
  key: number;
  name: string;
  file: DeliveredFile | null;
}

/** What the user is writing in one chat: the words, the images and the documents. */
interface Draft {
  text: string;
  attached: Attached[];
  docs: Dropped[];
  /** Files picked after "@" (ADR 0076): attached on send if the text still names them. */
  chosen: FileReference[];
  edits?: { past: DraftText[]; future: DraftText[] } | undefined;
}
type DraftText = Pick<Draft, "text" | "chosen">;
const BLANK: Draft = { text: "", attached: [], docs: [], chosen: [] };

/** What of a draft is kept in the browser (case A7): only what the gateway already holds. */
function toSaved(d: Draft): SavedDraft {
  return {
    text: d.text,
    chosen: d.chosen,
    images: d.attached.flatMap((a) => (a.image ? [a.image] : [])),
    docs: d.docs.flatMap((x) => (x.file ? [{ name: x.name, file: x.file }] : [])),
  };
}

/** Drafts as one, in order, each one's words after the last's (as editing waiting messages). */
function joined(parts: Draft[]): Draft | null {
  if (parts.length === 0) return null;
  let text = "";
  const chosen: FileReference[] = [];
  for (const part of parts) {
    if (!part.text) continue;
    if (text) text += "\n\n";
    chosen.push(...part.chosen.map((picked) => ({ ...picked, at: picked.at + text.length })));
    text += part.text;
  }
  return {
    text,
    chosen,
    attached: parts.flatMap((p) => p.attached),
    docs: parts.flatMap((p) => p.docs),
  };
}

/** A message Send handed on stays in this browser until Enzo has it (case A7). */
const OUTBOX: Outbox = {
  keep: (chat, { id, text, draft }) =>
    keepUnsent(chat, {
      id,
      sent: text,
      text: draft.text,
      chosen: [...draft.chosen],
      images: draft.images.map(({ image }) => image),
      docs: (draft.documents ?? []).map((file) => ({ name: file.name, file })),
    }),
  received,
};

function fromSaved(d: SavedDraft, key: () => number): Draft {
  return {
    text: d.text,
    chosen: d.chosen,
    attached: d.images.map((image) => ({
      key: key(),
      name: image.name ?? "",
      preview: null,
      image,
    })),
    docs: d.docs.map(({ name, file }) => ({ key: key(), name, file })),
  };
}
type Change<T> = T | ((before: T) => T);

/** What can open over the app: Settings, a page of its own, and the small Fork dialog. */
type Panel = "settings" | "fork";

/** Waits before opening the live event stream again. */
const FEED_RETRY_MS = 5000;

/** What the file picker and a drop take: images, the documents Enzo reads (ADR 0042) and
 * recordings to turn into text (ADR 0078). */
const PICKABLE = [
  "image/png,image/jpeg,image/gif,image/webp,image/bmp",
  ...DOCUMENT_EXTENSIONS,
].join(",");

/** Said when the chat's model can't see images, before anything is sent (#53). */
export const CANT_SEE =
  "The current model can't see images. Choose one that can in the model menu.";

/** The longest the boot cover waits for the gateway's answer on setup. */
const HOLD_MS = 4000;
const SETUP_DONE = "enzo.setup.done";

/** This browser saw setup finished before: Home can show at once. */
function setupSeenDone(): boolean {
  try {
    return localStorage.getItem(SETUP_DONE) === "1";
  } catch {
    return false; // storage off: wait for the gateway
  }
}

function rememberSetupDone(done: boolean) {
  try {
    if (done) localStorage.setItem(SETUP_DONE, "1");
    else localStorage.removeItem(SETUP_DONE);
  } catch {
    // storage off: the cover waits for the gateway each time
  }
}

/** "Goes by Ada Lovelace." → "AL"; Enzo's own "E" until the user gives a name. */
export function initialsOf(memory: string | undefined): string {
  const name = memory?.match(/^Goes by (.+)\.$/)?.[1]?.trim();
  if (!name) return "E";
  const words = name.split(/\s+/).filter(Boolean);
  const letters = [words[0], words.length > 1 ? words[words.length - 1] : undefined]
    .map((w) => (w ? [...w][0] : ""))
    .join("");
  return letters.toLocaleUpperCase() || "E";
}

export function App({
  client,
}: {
  client: ChatClient &
    ApprovalsClient &
    RunningClient &
    AccountsClient &
    ImagesClient &
    FilesClient &
    LibraryClient &
    GoalsClient &
    ProjectsClient &
    MediaClient &
    PlaybooksClient &
    AboutClient &
    ConnectorsClient &
    ImportClient &
    MemoryClient &
    SpendingClient &
    ContextClient &
    QuietClient &
    LoginsClient &
    PersonaClient &
    FeedClient &
    IdeasClient &
    Pick<
      ChatsClient,
      | "mainChat"
      | "forkConversation"
      | "exportConversation"
      | "conversations"
      | "searchConversations"
      | "renameConversation"
      | "deleteConversation"
      | "pinConversation"
    > &
    TrashClient &
    HomeBoardClient &
    PreviewClient &
    VoiceClient &
    UpdateClient &
    LensClient &
    ControlClient &
    ScheduledTasksClient &
    SignedInClient &
    Pick<GatewayClient, "finishSetup"> &
    Partial<Pick<GatewayClient, "setup" | "callMe" | "name" | "image">>;
}) {
  // Back from a reload onto a new Enzo (ADR 0054): this tab's chat, and its unsent words.
  const [handoff] = useState(() => {
    const h = takeHandoff();
    if (h?.chat) browserMemory.set(h.chat);
    return h;
  });
  const chat = useChat(client, browserMemory, "web", { outbox: OUTBOX });
  const {
    state,
    decide,
    deciding,
    chooseBrain,
    refreshBrains,
    newChat,
    openChat,
    stop,
    keep,
    pinned,
  } = chat;
  const { sendOrQueue, takeBack, reorder, sendAgain, reminded, catchUp } = chat;
  const waiting = state.waiting;
  const working = state.status === "streaming";
  // Each chat keeps its own unsent draft: opening another chat (from the feed) never carries
  // the words or files into it, and coming back finds them. An upload finishes into the draft
  // of the chat it started in (it holds the setters of the moment it started).
  // Words handed over before the first chat opened belong to it (see `opened` below).
  const nextKey = useRef(0);
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() =>
    handoff?.text ? { "": { ...BLANK, text: handoff.text } } : {},
  );
  const here = state.conversationId ?? "";
  // What the last export did (EZ-03): saved where, or why not; shown only in its own chat.
  const [exported, setExported] = useState<{ chat: string; ok: boolean; text: string } | null>(
    null,
  );
  const exportChat = async () => {
    try {
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const file = await client.exportConversation(here, zone);
      await saveFile(client, file.path, file.name);
      const kept = state.temporary ? "" : ", and kept it in the Library";
      setExported({ chat: here, ok: true, text: `Saved this chat as ${file.location}${kept}.` });
    } catch (e: unknown) {
      setExported({ chat: here, ok: false, text: `Couldn't export this chat: ${reasonOf(e)}` });
    }
  };
  const { text, attached, docs, chosen } = drafts[here] ?? BLANK;
  const edit = <K extends keyof Draft>(field: K, change: Change<Draft[K]>) =>
    setDrafts((all) => {
      const draft = all[here] ?? BLANK;
      const value =
        typeof change === "function"
          ? (change as (before: Draft[K]) => Draft[K])(draft[field])
          : change;
      return { ...all, [here]: { ...draft, [field]: value } };
    });
  const setText = (change: Change<string>, caret?: number, inputType?: string) =>
    setDrafts((all) => {
      const draft = all[here] ?? BLANK;
      const text = typeof change === "string" ? change : change(draft.text);
      const chosen = editReferences(draft.text, text, draft.chosen, caret);
      const previous = { text: draft.text, chosen: draft.chosen };
      const { past = [], future = [] } = draft.edits ?? {};
      if (inputType === "historyUndo" || inputType === "historyRedo") {
        const undo = inputType === "historyUndo";
        const from = undo ? past : future;
        const to = undo ? future : past;
        const index = from.findLastIndex((entry) => entry.text === text);
        const restored = from[index];
        if (!restored) return { ...all, [here]: { ...draft, text, chosen, edits: undefined } };
        const remaining = from.slice(0, index);
        const moved = [...to, previous].slice(-32);
        const edits = undo
          ? { past: remaining, future: moved }
          : { past: moved, future: remaining };
        return { ...all, [here]: { ...draft, ...restored, edits } };
      }
      const edits =
        caret === undefined ? undefined : { past: [...past, previous].slice(-32), future: [] };
      return { ...all, [here]: { ...draft, text, chosen, edits } };
    });
  const setAttached = (change: Change<Attached[]>) => edit("attached", change);
  const setDocs = (change: Change<Dropped[]>) => edit("docs", change);
  // What was written before the first chat opened (the gateway was away) belongs to it. Moved
  // during render, so no frame ever shows an empty box.
  const [opened, setOpened] = useState(here);
  if (opened !== here) {
    setOpened(here);
    if (opened === "")
      setDrafts(({ "": first, ...rest }) => (first ? { ...rest, [here]: first } : rest));
  }
  // A chat's unsent draft comes back after a reload or a closed tab (case A7): read once, the
  // first time the chat opens in this tab, unless the tab already holds one for it.
  const [restored, setRestored] = useState<ReadonlySet<string>>(() => new Set());
  if (here && !restored.has(here)) {
    setRestored((done) => new Set(done).add(here));
    const key = () => nextKey.current++;
    // What Send handed on and Enzo never got comes first, as it was written first. One he did
    // get, but could not say so before the reload, is in the chat or waits there: not again.
    const has = new Set([
      ...waiting.map((w) => w.id),
      ...state.items.flatMap((x) => (x.role === "user" ? [x.text] : [])),
    ]);
    const unsent = peekUnsent(here).filter((m) => !has.has(m.id) && !has.has(m.sent));
    const kept = drafts[here] ? null : loadDraft(here);
    if (unsent.length > 0 || kept)
      setDrafts((all) => {
        const now = all[here] ?? (kept && fromSaved(kept, key));
        const back = joined([...unsent.map((m) => fromSaved(m, key)), ...(now ? [now] : [])]);
        return back ? { ...all, [here]: back } : all;
      });
  }
  // Kept as it changes, every chat's (an upload can finish into a chat left meanwhile). A
  // temporary chat's never is: it must not outlive the chat. Sending empties the draft, which
  // forgets it; from then on the message is the send path's to keep.
  const temporaryChats = useRef(new Set<string>());
  if (here && state.temporary) temporaryChats.current.add(here);
  else if (here) temporaryChats.current.delete(here);
  const kept = useRef<Record<string, Draft>>({});
  useEffect(() => {
    for (const [chat, draft] of Object.entries(drafts)) {
      if (!chat || kept.current[chat] === draft) continue;
      kept.current[chat] = draft;
      saveDraft(chat, temporaryChats.current.has(chat) ? null : toSaved(draft));
    }
  }, [drafts]);
  // Read back into the box, they are part of the draft kept above: no longer unsent.
  const putBack = useRef(new Set<string>());
  useEffect(() => {
    for (const chat of restored) {
      if (putBack.current.has(chat)) continue;
      putBack.current.add(chat);
      clearUnsent(chat);
    }
  }, [restored]);
  // A restored picture has no preview yet: read the kept copy back from the gateway.
  const previewing = useRef(new Set<number>());
  useEffect(() => {
    const read = client.image?.bind(client);
    if (!read) return;
    for (const a of drafts[here]?.attached ?? []) {
      if (!a.image || a.preview || previewing.current.has(a.key)) continue;
      previewing.current.add(a.key);
      const { key } = a;
      const chat = here;
      read(a.image.id)
        .then((blob) => {
          const preview = URL.createObjectURL(blob);
          setDrafts((all) => {
            const draft = all[chat];
            if (!draft?.attached.some((x) => x.key === key)) {
              URL.revokeObjectURL(preview);
              return all;
            }
            const attached = draft.attached.map((x) => (x.key === key ? { ...x, preview } : x));
            return { ...all, [chat]: { ...draft, attached } };
          });
        })
        .catch(() => {}); // shown by its name; sending still works
    }
  }, [client, drafts, here]);
  // Drafts of chats gone for good (deleted forever, an expired temporary chat) are forgotten
  // once a start. A chat in the trash keeps its draft, in case it comes back.
  useEffect(() => {
    let trash: Promise<Set<string>> | null = null;
    void prune(async (chat) => {
      try {
        await client.conversation(chat);
        return true;
      } catch (e: unknown) {
        if (!(e instanceof GatewayError && e.status === 404)) throw e;
        trash ??= client.trashedConversations(500).then((all) => new Set(all.map((c) => c.id)));
        return (await trash).has(chat);
      }
    });
  }, [client]);
  // The chats the user left, newest last, so Back reaches each one and the draft left there.
  const [trail, setTrail] = useState<string[]>([]);
  // Never the chat on screen: the user may have reopened it from the list instead of with Back.
  let behind = trail;
  while (here && behind.at(-1) === here) behind = behind.slice(0, -1);
  const leave = (open: () => Promise<unknown>) => {
    if (here && !blank) setTrail((left) => [...left, here]);
    void open();
  };
  // Where the URL hash says the app is: Home, Chat (the main chat) or Projects (every other
  // chat, and one chat's thread). Back and Forward walk through them. A place the app opened
  // itself is claimed, so only a hash it did not set (Back, Forward, a typed address) is read.
  const [hash, navigate] = useHash();
  const claimed = useRef<string | null>(null);
  const go = (to: string) => {
    claimed.current = to;
    navigate(to);
  };
  const [homeOpen, setHomeOpen] = useState(true);
  const wide = useWide();
  const asked = parseHash(hash);
  // Wide windows show Home as a column beside Chat, or as the whole window when "home" is asked
  // for (the column's Full window button, Back, or a typed address), as the reference app's full-screen Home.
  const where = asked;
  /** The place a chat is in: the main chat is Chat, every other one a project. */
  const placeOf = (id: string, main = chats.find((c) => c.id === id)?.pinned) =>
    main ? "chat" : hashOf("projects", id);
  // The chat on screen is shown in Chat, or as a project's thread. Home has its composer too on a
  // narrow window: a message sent there shows where it goes.
  const inChat = where.place === "chat" || (where.place === "projects" && where.id !== null);
  const onHomePage = where.place === "home";
  // The lens looks only while its chat's frame or button is on screen.
  const lens = useLens(client, here, state.browser !== null, inChat || onHomePage);
  // Taking control of the browser (ADR 0111) needs the routes; old SDKs and tests may lack them.
  const canControl = Boolean(client.takeBrowserControl);
  // A new chat of any kind opens as a project, with the cursor in its message box.
  const startChat = async (temporary: boolean) => {
    if (here && !blank) setTrail((left) => [...left, here]);
    const id = await newChat({ temporary });
    if (id === null) return;
    go(id ? hashOf("projects", id) : "chat");
    setTypeNext((n) => n + 1);
  };
  // The main chat is never kept for a new one, blank or not: the message would start it instead.
  const startNew = () => {
    if (blank && !state.temporary && !state.pinned) {
      go(here ? hashOf("projects", here) : "chat");
      setTypeNext((n) => n + 1);
    } else void startChat(false);
  };
  const back = () => {
    const previous = behind.at(-1);
    if (!previous) return;
    setTrail(behind.slice(0, -1));
    void openChat(previous);
  };
  const [imageError, setImageError] = useState<string | null>(null);
  const [speaking, setSpeaking] = useState(false);
  // A chat with nothing in it, said, typed or being recorded: New chat keeps it, and Back never
  // returns to it.
  const blank =
    state.items.length === 0 &&
    state.approvals.length === 0 &&
    !state.draft &&
    !text.trim() &&
    attached.length === 0 &&
    docs.length === 0 &&
    !speaking;
  const picker = useRef<HTMLInputElement>(null);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [mode, sky, setMode] = useAppearance();
  const update = useUpdate(client, { leaving: () => ({ chat: here || null, text }) });
  const [section, setSection] = useState<SettingsSection | null>(null);
  // A section picked from the list: Escape goes back to the list. One opened straight from a
  // link ("Connect an account") never showed the list, so there Escape closes Settings.
  const [fromList, setFromList] = useState(false);
  /** Accounts opens on the steps for a Google sign-in app: a sign-in found there was none. */
  const [googleSetup, setGoogleSetup] = useState(false);
  /** Settings on its first page, or on a section ("Connect an account" opens Accounts). */
  const openSettings = (to?: SettingsSection) => {
    setGoogleSetup(false);
    setSection(to ?? null);
    setFromList(false);
    setPanel("settings");
  };
  const openGoogleSetup = () => {
    openSettings("Accounts");
    setGoogleSetup(true);
  };
  // An account was connected or signed out of, on any screen: the others offer what is left.
  const [accountChanges, setAccountChanges] = useState(0);
  const accountsChanged = () => {
    setAccountChanges((n) => n + 1);
    void refreshBrains();
  };
  // The front page shares Home with the ideas: one dismissed there must not stay on the desk.
  const [deskRead, setDeskRead] = useState(0);
  const [unread, setUnread] = useState(0);
  // Counts up on each live event: Home reads itself again (at most once a second).
  const [gatewayEvents, setGatewayEvents] = useState(0);
  const countFeed = useCallback(() => {
    setGatewayEvents((n) => n + 1);
    client.feed().then(
      (f) => setUnread(f.unread),
      () => {},
    );
  }, [client]);
  // What is new in the feed: counted when the app opens and again on each live event (a
  // reminder, a report, a helper's news). After a gap the stream opens again and counts then.
  // The first count does not wait for the stream: a proxy can hold its start back (Vite's does).
  useEffect(countFeed, [countFeed]);
  useEffect(() => {
    const stop = new AbortController();
    void (async () => {
      while (!stop.signal.aborted) {
        try {
          const opened = () => {
            countFeed();
            void catchUp(); // what happened in the chat on screen while the stream was away
          };
          for await (const event of client.events(stop.signal, opened)) {
            // A chat's own news: this window follows the one it shows (ADR 0117).
            if (event.kind === "chat") reminded(event);
            else countFeed();
          }
        } catch {
          // the gateway is down or restarting: try again below
        }
        await new Promise((resolve) => setTimeout(resolve, FEED_RETRY_MS));
      }
    })();
    return () => stop.abort();
  }, [client, countFeed, reminded, catchUp]);
  const composer = useRef<HTMLTextAreaElement>(null);
  const measure = useRef<HTMLTextAreaElement>(null);
  // The bubble menu (Copy, Reply), the open report, and the quote a reply will carry.
  const [menu, setMenu] = useState<MenuTarget | null>(null);
  const [reader, setReader] = useState<string | null>(null);
  const [replyTo, setReplyTo] = useState<{ chat: string; text: string } | null>(null);
  const [example, setExample] = useState(0);
  const [field, setField] = useState({ height: 30, multi: false });
  // Focus for the message box once an open panel has closed: until then the app is inert
  // and a browser refuses the focus. Effects run after the closing panel gives focus back.
  const [typeNext, setTypeNext] = useState(0);
  useEffect(() => {
    if (typeNext > 0) composer.current?.focus();
  }, [typeNext]);
  const end = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const followReply = useRef(true);
  const [showLatest, setShowLatest] = useState(false);
  // On a phone the message box is narrow: a long hint would wrap and make the box taller.
  const roomy = useMedia(ROOMY);
  // The list of projects: more on request, read again after each change made from it.
  const [listed, setListed] = useState(CHATS_PAGE);
  const [changed, setChanged] = useState(0);
  // A kept temporary chat joins the list: its keep is part of what the list depends on.
  const chats = useChats(
    client,
    `${here} ${state.status} ${state.temporary} ${unread} ${changed}`,
    listed,
  );
  const relist = () => setChanged((n) => n + 1);
  const actions: ChatActions = {
    onRename: async (id, title) => {
      await client.renameConversation(id, title);
      relist();
    },
    onMakeMain: async (id) => {
      await client.pinConversation(id);
      // There is one main chat: the open one is it now, or stopped being it.
      pinned(id === here);
      relist();
    },
    onDelete: async (id) => {
      await client.deleteConversation(id);
      setTrail((left) => left.filter((c) => c !== id));
      relist();
      if (id === here) await newChat();
    },
  };
  const openMain = () => leave(async () => openChat(await client.mainChat()));
  /** A tab of the capsule. Chat is the main chat: from anywhere else it opens it. */
  const goPlace = (place: PlaceName) => {
    if (place === "chat" && where.place !== "chat") {
      go("chat");
      if (!state.pinned) openMain();
    } else go(place);
  };
  /** A chat opened from Projects, a search or Home: Chat if it is the main one, else its thread. */
  const openThread = (id: string, reread = false) => {
    go(placeOf(id));
    if (id !== here) leave(() => openChat(id));
    else if (reread) void openChat(id); // what arrived since shows, with no step back
  };
  // Back, Forward and a typed address: the chat the hash names opens, once the first one has.
  const ready = state.status !== "connecting" && state.status !== "offline";
  const firstRead = useRef(true);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only a new hash is read, not each render
  useEffect(() => {
    if (!ready || claimed.current === hash) return;
    claimed.current = hash;
    const first = firstRead.current;
    firstRead.current = false;
    if (first && hash === "") return; // no place asked for: the chat last open
    if (asked.place === "projects" && asked.id && asked.id !== here) void openChat(asked.id);
    else if (asked.place === "chat" && !state.pinned)
      void client.mainChat().then((id) => openChat(id));
  }, [hash, ready]);
  const [searching, setSearching] = useState(false);
  const showSearch = () => setSearching(true);
  useSearchShortcut(showSearch);
  /** What a Needs you card opens: its chat, scrolled to the card that waits there. */
  const openNeed = (opens: HomeOpens) => {
    if (opens.kind !== "chat" || !opens.conversation_id) return;
    openThread(opens.conversation_id, true);
    // The chat is read first: look for its card until it is on screen.
    const until = Date.now() + 3000;
    const look = setInterval(() => {
      const card = document.querySelector(".conversation .approval");
      if (card) {
        clearInterval(look);
        card.scrollIntoView?.({ block: "center" });
      } else if (Date.now() > until) clearInterval(look);
    }, 100);
  };
  // "Make a panel: …" from Home's New panel card goes to the main chat, which opens first.
  const [making, setMaking] = useState<string | null>(null);
  const opening = useRef(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only what the words wait for
  useEffect(() => {
    if (making === null) {
      opening.current = false;
      return;
    }
    if (!state.pinned) {
      if (where.place !== "chat") go("chat");
      if (state.status === "ready" && !opening.current) {
        opening.current = true;
        openMain();
      }
      return;
    }
    if (where.place !== "chat") return go("chat");
    if (!here || (state.status !== "ready" && state.status !== "streaming")) return;
    setMaking(null);
    sendOrQueue({ text: making, chosen: [], documents: [], images: [] });
  }, [making, state.pinned, state.status, where.place, here]);
  // Stable, so the search box searches again only when its words change.
  const searchChats = useCallback((q: string) => client.searchConversations(q), [client]);
  const busy = state.status !== "ready";
  // Home's card states live here, so a card that sent words to Chat is still working, or Done,
  // when Home opens again (a narrow window shows Home and Chat one at a time).
  const [cardsGone, setCardsGone] = useState(0);
  const homeCards = useCardStates(busy, setMaking, () => setCardsGone((n) => n + 1));
  const nothingConnected = state.brains.length > 0 && !state.brains.some((b) => b.available);
  const empty = state.items.length === 0 && !state.draft && state.approvals.length === 0;
  const modelReady = state.brains.some((b) => b.available);
  // First run (new look §6): with a model and no Google yet, the welcome offers Google next.
  // Read from Home's setup step, again whenever Settings closes or an account was connected.
  const [googleNext, setGoogleNext] = useState(false);
  const welcoming = empty && modelReady && panel !== "settings";
  // biome-ignore lint/correctness/useExhaustiveDependencies: `accountChanges` is the signal
  useEffect(() => {
    if (!welcoming) return;
    let gone = false;
    client.home(Intl.DateTimeFormat().resolvedOptions().timeZone).then(
      (h) => !gone && setGoogleNext(h.setup?.step === "google"),
      () => !gone && setGoogleNext(false),
    );
    return () => {
      gone = true;
    };
  }, [client, welcoming, accountChanges]);
  // The first run (onboarding) shows until setup is finished once. An SDK without /setup never
  // shows it. Asked again when the gateway is back, so a browser that loaded offline still gets it.
  const [firstRun, setFirstRun] = useState(false);
  const online = state.status !== "offline" && state.status !== "connecting";
  // Until the gateway says whether setup is done, a cover hides Home: otherwise Home shows first
  // and the first run jumps over it. A browser that saw setup done once skips the cover; the
  // cover never stays longer than HOLD_MS, nor once the gateway is offline.
  const [setupKnown, setSetupKnown] = useState(() => !client.setup || setupSeenDone());
  useEffect(() => {
    if (setupKnown) return;
    if (state.status === "offline") return setSetupKnown(true);
    const give = setTimeout(() => setSetupKnown(true), HOLD_MS);
    return () => clearTimeout(give);
  }, [setupKnown, state.status]);
  useEffect(() => {
    if (!online || !client.setup) return;
    let gone = false;
    client.setup().then(
      (s) => {
        if (gone) return;
        setFirstRun(!s.done);
        rememberSetupDone(s.done);
        setSetupKnown(true);
      },
      () => !gone && setSetupKnown(true),
    );
    return () => {
      gone = true;
    };
  }, [client, online]);
  // The avatar shows what the user is called, from the name they gave (the first run, Memory).
  const [initials, setInitials] = useState("E");
  useEffect(() => {
    if (!online || firstRun || !client.name) return;
    let gone = false;
    client.name().then(
      (m) => !gone && setInitials(initialsOf(m?.text)),
      () => undefined,
    );
    return () => {
      gone = true;
    };
  }, [client, online, firstRun]);
  /** The first run's first ask: the main chat opens and sends it, as if typed there. */
  const askFirst = (ask: string) => {
    setFirstRun(false);
    rememberSetupDone(true);
    go("chat");
    sendOrQueue({ text: ask, chosen: [], documents: [], images: [] });
  };
  /** "Not now": setup counts as finished, so neither the welcome nor Home asks again. */
  const skipGoogle = () => {
    setGoogleNext(false);
    void client.finishSetup().catch(() => undefined);
  };

  useEffect(() => {
    const scroller = wide ? stage.current : document.scrollingElement;
    const target = wide ? stage.current : window;
    if (!scroller || !target) return;
    const track = () => {
      const distance = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
      followReply.current = distance <= 96;
      setShowLatest(!followReply.current);
    };
    target.addEventListener("scroll", track, { passive: true });
    return () => target.removeEventListener("scroll", track);
  }, [wide]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: a different chat starts at its end
  useEffect(() => {
    followReply.current = true;
    setShowLatest(false);
  }, [here]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: new content can move the end
  useEffect(() => {
    if (followReply.current) end.current?.scrollIntoView?.({ block: "end" });
  }, [here, state.items.length, state.draft, state.approvals.length, state.working]);

  const jumpToLatest = () => {
    followReply.current = true;
    setShowLatest(false);
    end.current?.scrollIntoView?.({ block: "end" });
    composer.current?.focus({ preventScroll: true });
  };

  const uploading =
    speaking || attached.some((a) => a.image === null) || docs.some((d) => d.file === null);
  const filled = text.trim() !== "" || attached.length > 0 || docs.length > 0;
  const submit = (e?: FormEvent, later = false) => {
    e?.preventDefault();
    const images = attached.flatMap((a) => (a.image ? [{ image: a.image }] : []));
    const files = docs.flatMap((d) => (d.file ? [d.file] : []));
    const value = text.trim();
    // While Enzo works, the message joins the job, or waits for its end (ADR 0117).
    const waits = working || waiting.length > 0;
    if ((!value && images.length === 0 && files.length === 0) || (busy && !waits) || uploading)
      return;
    if (onHomePage) go(placeOf(here)); // sent from Home: the chat it goes to shows
    setText("");
    for (const a of attached) if (a.preview) URL.revokeObjectURL(a.preview);
    setAttached([]);
    setDocs([]);
    const leading = text.length - text.trimStart().length;
    const quote = replyTo?.chat === here ? replyTo.text : null;
    const lead = quote ? withQuote(quote, "") : "";
    setReplyTo(null);
    const draft = {
      text: lead + value,
      chosen: chosen.map((reference) => ({
        ...reference,
        at: reference.at - leading + lead.length,
      })),
      documents: files,
      images,
    };
    sendOrQueue(draft, { later });
    if (waits) composer.current?.focus(); // the button pressed goes with the words
  };

  const editWaiting = async (id: string) => {
    const taken = await takeBack(id);
    if (!taken) return; // Enzo has it already: the chat shows it
    const back = [taken];
    const images = back.flatMap((part) =>
      part.images.map(({ image }) => ({
        key: nextKey.current++,
        name: image.name ?? "",
        preview: null,
        image,
      })),
    );
    const files = back.flatMap((part) =>
      (part.documents ?? []).map((file) => ({ key: nextKey.current++, name: file.name, file })),
    );
    setDrafts((all) => {
      const draft = all[here] ?? BLANK;
      let text = "";
      const chosen: FileReference[] = [];
      for (const part of [...back, draft]) {
        if (!part.text) continue;
        if (text) text += "\n\n";
        chosen.push(...part.chosen.map((picked) => ({ ...picked, at: picked.at + text.length })));
        text += part.text;
      }
      return {
        ...all,
        [here]: {
          text,
          attached: [...images, ...draft.attached],
          docs: [...files, ...draft.docs],
          chosen,
        },
      };
    });
    composer.current?.focus();
  };

  // Playbooks are commands too: "/weekly-review …" runs one (ADR 0060). Read again after each
  // reply, which may have saved one.
  const [playbooks, setPlaybooks] = useState<Playbook[]>([]);
  useEffect(() => {
    if (state.status === "ready")
      client.playbooks().then(
        (list) => setPlaybooks(list.playbooks),
        () => {},
      );
  }, [client, state.status]);
  const commands = /^\/[a-z0-9-]*$/.test(text)
    ? playbooks.filter((p) => p.title !== null && p.name.startsWith(text.slice(1)))
    : [];
  const pickPlaybook = (name: string) => {
    setText(`/${name} `);
    composer.current?.focus();
  };

  // "@words" lists files in the Enzo folder and code projects to name (EZ-08, ADR 0076).
  const [found, setFound] = useState<{ q: string; files: FoundFile[] }>({ q: "", files: [] });
  const at = atWord(text);
  useEffect(() => {
    if (at === null) return;
    let current = true;
    const wait = setTimeout(() => {
      client.findFiles(at).then(
        (files) => current && setFound({ q: at, files }),
        () => current && setFound({ q: at, files: [] }), // no list is no harm: "@" stays text
      );
    }, 120);
    return () => {
      current = false;
      clearTimeout(wait);
    };
  }, [at, client]);
  const matches = at !== null && found.q === at ? found.files : [];
  // The highlighted file: ↑↓ move it, Tab or Enter take it; new words start at the top.
  const [highlight, setHighlight] = useState({ q: "", i: 0 });
  const fileIndex = highlight.q === at ? Math.min(highlight.i, matches.length - 1) : 0;
  const pickFile = (path: string) => {
    setDrafts((all) => {
      const draft = all[here] ?? BLANK;
      if (atWord(draft.text) === null) return all;
      const text = chooseFile(draft.text, path);
      const at = text.length - path.length - 2;
      const chosen = editReferences(draft.text, text, draft.chosen).filter(
        (picked) => picked.at !== at,
      );
      return {
        ...all,
        [here]: { ...draft, text, chosen: [...chosen, { at, path }], edits: undefined },
      };
    });
    composer.current?.focus();
  };

  /** A document is saved in the Enzo folder at once, so a problem shows before sending. */
  const drop = (files: File[]) => {
    for (const file of files) {
      const key = nextKey.current++;
      setDocs((all) => [...all, { key, name: file.name, file: null }]);
      client
        .uploadDocument(file, { name: file.name, type: file.type, temporary: state.temporary })
        .then((saved) =>
          setDocs((all) => all.map((d) => (d.key === key ? { ...d, file: saved } : d))),
        )
        .catch((err: unknown) => {
          setDocs((all) => all.filter((d) => d.key !== key));
          const why =
            err instanceof Error ? err.message.replace(/^.*?HTTP \d+: /, "") : String(err);
          setImageError(`Couldn't attach ${file.name}: ${why}`);
        });
    }
  };

  /** Each image is kept by the gateway at once, so a problem shows before sending. */
  const attach = (files: File[], source: ImageSource) => {
    const cannot = files.filter((f) => !f.type.startsWith("image/") && !isDocument(f.name));
    setImageError(
      cannot.length > 0
        ? `Enzo can't read ${cannot.map((f) => f.name).join(", ")}. It takes images, PDF, Word (.docx), PowerPoint (.pptx), text, Markdown, CSV, web pages and recordings.`
        : null,
    );
    drop(files.filter((f) => !f.type.startsWith("image/") && isDocument(f.name)));
    for (const file of files.filter((f) => f.type.startsWith("image/"))) {
      const key = nextKey.current++;
      const preview = URL.createObjectURL(file);
      setAttached((all) => [...all, { key, name: file.name, preview, image: null }]);
      client
        .uploadImage(file, { source, name: file.name, type: file.type })
        .then((image) =>
          setAttached((all) => all.map((a) => (a.key === key ? { ...a, image } : a))),
        )
        .catch((err: unknown) => {
          URL.revokeObjectURL(preview);
          setAttached((all) => all.filter((a) => a.key !== key));
          const why =
            err instanceof Error ? err.message.replace(/^.*?HTTP \d+: /, "") : String(err);
          setImageError(`Couldn't attach ${file.name || "the image"}: ${why}`);
        });
    }
  };
  const remove = (key: number) =>
    setAttached((all) => {
      const gone = all.find((a) => a.key === key);
      if (gone?.preview) URL.revokeObjectURL(gone.preview);
      return all.filter((a) => a.key !== key);
    });
  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = [...e.clipboardData.files].filter(
      (f) => f.type.startsWith("image/") || isDocument(f.name),
    );
    if (files.length === 0) return; // text pastes as text
    e.preventDefault();
    attach(files, "pasted");
  };
  // Anywhere in the app: a file dropped beside the message box made the browser open it instead.
  const takeDropped = useRef((_files: File[]) => {});
  takeDropped.current = (files) => {
    if (inChat && panel === null) attach(files, "file");
  };
  useEffect(() => {
    const over = (e: DragEvent) => {
      if (e.dataTransfer?.types.includes("Files")) e.preventDefault();
    };
    const drop = (e: DragEvent) => {
      const files = [...(e.dataTransfer?.files ?? [])];
      if (files.length === 0) return;
      e.preventDefault();
      takeDropped.current(files);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
    };
  }, []);

  // Enter sends; Shift+Enter is a new line (and IME composition is left alone).
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    const [first] = commands;
    if (e.key === "Tab" && first) {
      e.preventDefault(); // completes the playbook's name
      return pickPlaybook(first.name);
    }
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && matches.length > 0) {
      e.preventDefault(); // moves through the files, not the text
      const step = e.key === "ArrowDown" ? 1 : -1;
      return setHighlight({ q: at ?? "", i: (fileIndex + step + matches.length) % matches.length });
    }
    const file = matches[fileIndex];
    const enter = e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing;
    if ((e.key === "Tab" || enter) && file) {
      e.preventDefault(); // names the highlighted file; Enter sends once the list is gone
      return pickFile(file.path);
    }
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
  };

  /** What the user said joins what they typed, to read before sending. */
  const heard = (said: string) => {
    setText((before) => (before.trim() ? `${before.trimEnd()} ${said}` : said));
    composer.current?.focus();
  };

  const suggest = (s: string) => {
    setText(s);
    composer.current?.focus();
  };

  /** An idea from the front page joins what the user was writing; nothing typed is lost. */
  const write = (idea: string) => {
    setText((draft) => (draft.trim() ? `${draft.trimEnd()}\n\n${idea}` : idea));
    composer.current?.focus();
  };

  // An empty, quiet chat shows three example hints in turn; the round button shows the next now.
  const hinting = empty && !text && state.status === "ready" && waiting.length === 0;
  // biome-ignore lint/correctness/useExhaustiveDependencies: a tap on the round button restarts the wait
  useEffect(() => {
    if (!hinting) return;
    const next = setTimeout(() => setExample((n) => (n + 1) % EXAMPLES.length), EXAMPLE_MS);
    return () => clearTimeout(next);
  }, [hinting, example]);
  // The message box grows with its words: a hidden twin measures them, so the height can animate.
  // biome-ignore lint/correctness/useExhaustiveDependencies: measured again when the words change
  useLayoutEffect(() => {
    const twin = measure.current;
    if (!twin) return;
    const height = Math.min(Math.max(twin.scrollHeight, 30), 196);
    setField((was) =>
      was.height === height && was.multi === height > 34 ? was : { height, multi: height > 34 },
    );
  }, [text, inChat, onHomePage, roomy]);
  const reply = replyTo?.chat === here ? replyTo.text : null;
  const replyWith = (words: string) => {
    if (onHomePage) go(placeOf(here)); // a card on Home: the chat shows, with the quote
    setReplyTo({ chat: here, text: words });
    setMenu(null);
    setReader(null);
    setTypeNext((n) => n + 1);
  };
  const scrollToApproval = () =>
    document.querySelector(".conversation .approval")?.scrollIntoView?.({ block: "center" });

  // The gateway wants a token (ADR 0097): this browser has no sign-in cookie yet. `enzo web` gives it.
  if (state.status === "offline" && state.error?.includes("HTTP 401")) {
    return <SignedOut onShown={forgetAll} />;
  }

  /** Where a model account is missing: ChatGPT in one press, or Accounts for the others. */
  const connectModel = (
    <ConnectModel
      client={client}
      className="pill-step needs"
      onChange={accountsChanged}
      onOther={() => openSettings("Accounts")}
    />
  );
  const lastUser = state.items.findLastIndex((x) => x.role === "user");
  // "Read": Enzo has started on the user's latest message.
  const read =
    lastUser >= 0 &&
    (state.items.length - 1 > lastUser || state.draft !== "" || state.status === "streaming");
  const extras = (item: ChatItem) => (
    <>
      {item.unsent && <small className="unsent"> Not sent</small>}
      {item.sources && item.sources.length > 0 && <Sources sources={item.sources} />}
      {item.used && <Used used={item.used} />}
      {fallbackWords(item.stats?.usage) && (
        <small className="by">{fallbackWords(item.stats?.usage)}</small>
      )}
      {item.cards && item.cards.length > 0 && <Cards cards={item.cards} onChoose={suggest} />}
      {item.unchecked && item.unchecked.length > 0 && (
        <p className="unchecked">{uncheckedWords(item.unchecked)}</p>
      )}
      {item.files && item.files.length > 0 && <Files files={item.files} client={client} />}
      {answeredBy(item) && <small className="by">{answeredBy(item)}</small>}
    </>
  );
  const renderItem = (item: ChatItem, i: number) => {
    // The transcript only ever appends: a row's place is its identity.
    const key = `row-${i}`;
    if (item.role === "step")
      return (
        <li key={key} className="step" data-side="left">
          <StepPill item={item} />
          {item.tool === "make_panel" && item.status === "ok" && item.callId && (
            <PanelPreview
              client={client}
              chat={here || null}
              callId={item.callId}
              again={state.status}
              onAdded={() => setGatewayEvents((n) => n + 1)}
            />
          )}
        </li>
      );
    if (item.role === "user") {
      const { quote, rest } = splitQuote(userText(item));
      return (
        <li key={key} className="user" data-side="right">
          <Bubble side="right" text={rest} time={item.at} onMenu={setMenu}>
            {quote && (
              <span className="quoted">
                <span className="corner" aria-hidden="true" />
                {quote}
              </span>
            )}
            {rest}
            {item.unsent && <small className="unsent"> Not sent</small>}
          </Bubble>
          {item.joined ? (
            <small className="read">{JOINED}</small>
          ) : (
            read && i === lastUser && <small className="read">Read</small>
          )}
        </li>
      );
    }
    if (item.role === "assistant")
      return (
        <li key={key} className="assistant" data-side="left">
          <ReplyBody text={item.text} onMenu={setMenu} onOpen={setReader} />
          <div className="extras">{extras(item)}</div>
        </li>
      );
    return (
      <li key={key} className={item.role} data-side="left">
        <Bubble side="left" text={item.text} onMenu={setMenu}>
          {item.failure === "not_connected" ? (
            <>
              No model account is connected yet.
              <span className="chat-welcome-step">{connectModel}</span>
            </>
          ) : (
            item.text
          )}
          {extras(item)}
        </Bubble>
      </li>
    );
  };

  const cards = (
    <HomeBoard
      client={client}
      chat={state.conversationId}
      version={state.items}
      refresh={`${gatewayEvents} ${deskRead} ${state.approvals.length} ${cardsGone} ${accountChanges}`}
      unread={unread}
      onSeen={setUnread}
      onOpenChat={(id) => openThread(id, true)}
      onOpenNeed={openNeed}
      onOpenAccounts={() => openSettings("Accounts")}
      onGoogleSetup={openGoogleSetup}
      askedInChat={empty && where.place === "chat" && (nothingConnected || googleNext)}
      onAccounts={accountsChanged}
      onWrite={write}
      onStartIdea={async (idea) => {
        // A new chat with the idea in the message box, to read, change and send.
        const id = await newChat();
        if (id === null) return false; // the idea stays open, to try again
        if (here && !blank) setTrail((left) => [...left, here]);
        go(id ? hashOf("projects", id) : "chat");
        setDrafts((all) => ({ ...all, [id]: { ...BLANK, text: idea } }));
        setTypeNext((n) => n + 1);
        return true;
      }}
      onIdeasChange={() => setDeskRead((n) => n + 1)}
      onMakePanel={(words) => setMaking(`Make a panel: ${words}`)}
      busy={busy}
      onSend={setMaking}
      onMenu={setMenu}
      cards={homeCards}
    />
  );
  /** What each part of Settings holds, one glass group per part. */
  const sectionParts = (to: SettingsSection): ReactNode[] =>
    ({
      Accounts: [
        <Accounts key="a" client={client} onChange={accountsChanged} googleSetup={googleSetup} />,
        <SignedIn
          key="b"
          client={client}
          onSignedOut={() => {
            forgetAll(); // a signed-out browser keeps no one's words
            window.location.reload();
          }}
        />,
      ],
      Connections: [
        <Connectors
          key="c"
          client={client}
          onOpenAccounts={() => setSection("Accounts")}
          onGoogleSetup={openGoogleSetup}
          onAccounts={accountsChanged}
        />,
        <Logins key="l" client={client} />,
      ],
      Phone: [<Phone key="p" client={client} />],
      Enzo: [<PersonaPanel key="e" client={client} />],
      "About you": [<About key="a" client={client} />],
      Memories: [
        <SensitiveTopics key="s" client={client} />,
        <RememberedList key="r" client={client} />,
        <ImportMemories key="i" client={client} />,
      ],
      "Deleted chats": [<DeletedChats key="d" client={client} onRestored={relist} />],
      "Quiet hours": [<Quiet key="q" client={client} />],
      Spending: [<Spending key="s" client={client} />],
      "Images and videos": [<Media key="m" client={client} />],
      "Scheduled tasks": [
        <ScheduledTasks
          key="s"
          client={client}
          onOpenChat={(id) => {
            setPanel(null);
            openThread(id);
          }}
        />,
      ],
      "Code projects": [<Projects key="p" client={client} />],
      Playbooks: [<Playbooks key="p" client={client} />],
      Appearance: [<AppearancePanel key="a" value={mode} onChange={setMode} />],
      "About Enzo": [
        <AboutEnzo
          key="a"
          version={update.found?.current ?? null}
          card={<UpdateCard update={update} />}
          upToDate={update.found?.latest != null && !update.found.available}
        />,
        <Feedback key="f" version={update.found?.current ?? null} />,
      ],
    })[to];
  return (
    // An open Settings or Fork is modal: it sits outside the app (a portal), and the app is inert.
    <div
      className={[
        "app",
        "shell",
        wide && "is-wide",
        wide && homeOpen && !onHomePage && "home-open",
        wide && onHomePage && "home-full",
        panel === "settings" && "covered",
      ]
        .filter(Boolean)
        .join(" ")}
      inert={panel !== null}
    >
      {/* The first run paints its own sky over the whole screen: the one under it would only
          cost frames. */}
      {!firstRun && setupKnown && <Sky look={sky} />}
      {!firstRun && setupKnown && !wide && <Sky look={sky} band />}
      {!setupKnown && <div className="boot-hold" aria-hidden="true" />}
      {firstRun && (
        <FirstRun
          client={client}
          modelReady={modelReady}
          onSettings={openSettings}
          onGoogleSetup={openGoogleSetup}
          onAccounts={accountsChanged}
          onAsk={askFirst}
          onDone={() => {
            setFirstRun(false);
            rememberSetupDone(true);
            go("home");
          }}
        />
      )}
      <Controls
        wide={wide && !onHomePage}
        where={where}
        homeOpen={homeOpen}
        news={unread}
        update={update.pending}
        initials={initials}
        onHome={() => setHomeOpen((on) => !on)}
        onFullHome={() => go("home")}
        onPlace={goPlace}
        onProjects={() => go("projects")}
        onSearch={showSearch}
        onSettings={() => openSettings()}
      />
      {wide && homeOpen && !onHomePage && (
        <aside className="home-col" aria-label="Home">
          {cards}
        </aside>
      )}
      {wide && !homeOpen && where.place === "chat" && <Clock />}
      {onHomePage && !wide && (
        <section className="page" aria-label="Home">
          {cards}
        </section>
      )}
      {where.place === "projects" && where.id === null && (
        <div className="page">
          <ProjectsPage
            chats={chats}
            here={here}
            temporary={state.temporary}
            busy={busy}
            more={chats.length >= listed && listed < CHATS_MOST}
            capped={chats.length >= CHATS_MOST}
            onMore={() => setListed((n) => n + CHATS_PAGE)}
            onOpen={(id) => openThread(id)}
            onNew={startNew}
            onTemporary={() =>
              state.temporary ? go(hashOf("projects", here)) : void startChat(true)
            }
            actions={actions}
            search={searchChats}
            reach={
              state.status === "connecting"
                ? "connecting"
                : state.status === "offline"
                  ? "offline"
                  : "ok"
            }
          />
        </div>
      )}
      {panel === "settings" && (
        <SidePanel
          label="Settings"
          key="settings"
          onClose={() => setPanel(null)}
          // Escape in a section picked from the list goes back to it, as the back button does.
          onEscape={section && fromList ? () => setSection(null) : undefined}
          page
        >
          <Settings
            section={section}
            onSection={(to) => {
              setSection(to);
              setFromList(true);
            }}
            version={update.found?.current ?? null}
            update={<UpdateCard update={update} />}
            content={sectionParts}
            spending={client}
          />
        </SidePanel>
      )}
      {panel === "fork" && here && (
        <SidePanel label="Fork" key="fork" onClose={() => setPanel(null)}>
          <Fork
            client={client}
            chat={here}
            onForked={(id) => {
              setPanel(null);
              leave(() => openChat(id));
              go(hashOf("projects", id));
            }}
          />
        </SidePanel>
      )}

      {(inChat || onHomePage) && (
        <div className="stage">
          {inChat && (
            <ChatMenu>
              {(close) => (
                <>
                  <ModelPicker
                    brains={state.brains}
                    value={state.brain}
                    disabled={busy}
                    onChange={(choice) => void chooseBrain(choice)}
                  />
                  {state.context && <ContextMeter use={state.context} />}
                  {behind.length > 0 && (
                    <button
                      type="button"
                      className="item"
                      disabled={busy}
                      onClick={() => {
                        close();
                        back();
                      }}
                      aria-label="Back to the previous chat"
                    >
                      Back
                    </button>
                  )}
                  {here && !empty && (
                    <button
                      type="button"
                      className="item"
                      disabled={busy}
                      onClick={() => {
                        close();
                        setPanel("fork");
                      }}
                      aria-label="Fork this chat"
                    >
                      Fork
                    </button>
                  )}
                  {here && !empty && (
                    <button
                      type="button"
                      className="item"
                      onClick={() => {
                        close();
                        void exportChat();
                      }}
                      aria-label="Export this chat"
                    >
                      Export
                    </button>
                  )}
                </>
              )}
            </ChatMenu>
          )}

          <div ref={stage} className="thread">
            {onHomePage && wide && (
              <section className="page home-page" aria-label="Home">
                {cards}
              </section>
            )}
            {inChat && (
              <main className="conversation">
                {state.status === "connecting" && (
                  <p className="center muted" role="status">
                    Connecting…
                  </p>
                )}
                {state.status === "offline" && (
                  <p className="banner error" role="alert">
                    Can't reach Enzo right now. It keeps trying and picks up by itself.
                    {/* A bare HTTP code says nothing more; a reason (a wrong address) does. */}
                    {!/failed: HTTP \d+$/.test(state.error ?? "") && (
                      <small> {reasonOf(state.error)}</small>
                    )}
                  </p>
                )}

                {empty && state.status !== "offline" && state.status !== "connecting" && (
                  <section className="welcome" aria-label="Welcome">
                    {nothingConnected || googleNext ? (
                      <div className="chat-welcome">
                        {WELCOME.map((line) => (
                          <Bubble key={line} side="left" text={line} onMenu={setMenu}>
                            {line}
                          </Bubble>
                        ))}
                        {nothingConnected ? (
                          <>
                            <Bubble side="left" text={NEEDS_MODEL} onMenu={setMenu}>
                              {NEEDS_MODEL}
                            </Bubble>
                            <div className="chat-welcome-step">{connectModel}</div>
                          </>
                        ) : (
                          <>
                            <Bubble side="left" text={NEEDS_GOOGLE} onMenu={setMenu}>
                              {NEEDS_GOOGLE}
                            </Bubble>
                            <div className="chat-welcome-step">
                              <ConnectHere
                                client={client}
                                to="google"
                                className="pill-step needs"
                                onChange={accountsChanged}
                                onGoogleSetup={openGoogleSetup}
                                beside={
                                  <button type="button" className="link" onClick={skipGoogle}>
                                    Not now
                                  </button>
                                }
                              >
                                Sign in to Google
                              </ConnectHere>
                            </div>
                          </>
                        )}
                      </div>
                    ) : (
                      <ul className="suggestions">
                        {SUGGESTIONS.map((s) => (
                          <li key={s.label}>
                            <button type="button" onClick={() => suggest(s.fill)}>
                              {s.label}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                )}

                <ol className="items" aria-label="Conversation">
                  {chatRows(state.items).map((row) =>
                    "item" in row ? (
                      renderItem(row.item, row.at)
                    ) : (
                      <li
                        className="activity-run"
                        data-side="left"
                        key={`${here}-activity-${row.at}`}
                      >
                        <details>
                          <summary>Used {row.steps.length} tools</summary>
                          <ol>{row.steps.map(({ item, at }) => renderItem(item, at))}</ol>
                        </details>
                      </li>
                    ),
                  )}
                  {state.draft && (
                    <li className="assistant draft" data-side="left">
                      <ReplyBody live text={state.draft} onMenu={setMenu} onOpen={setReader} />
                    </li>
                  )}
                  {state.status === "streaming" && !state.draft && state.working === 0 && (
                    <li className="notice working" aria-hidden="true">
                      <span className="dots" />
                    </li>
                  )}
                </ol>

                <LensFrame lens={lens} onStop={() => void stop()} control={canControl} />
                {state.approvals.length > 0 && (
                  <div className="needs-row">
                    <NeedsYou onClick={scrollToApproval} />
                  </div>
                )}
                {state.approvals.map((a) => (
                  <ApprovalCard
                    key={a.id}
                    approval={a}
                    busy={deciding.includes(a.id)}
                    onDecide={(yes, session, typed) => void decide(a.id, yes, session, typed)}
                    onEdit={(ask) => {
                      // The edit goes once this reply ends (ADR 0060); this card gets its no.
                      sendOrQueue({ text: ask, chosen: [], documents: [], images: [] });
                      void decide(a.id, false);
                    }}
                  />
                ))}

                {state.error && state.status !== "offline" && (
                  <p className="banner error" role="alert">
                    {state.error}
                  </p>
                )}
                <div ref={end} className="end" />
              </main>
            )}
          </div>

          <footer className="dock">
            {showLatest && !empty && (
              <button
                type="button"
                className="jump-latest round"
                aria-label="Jump to the end"
                onClick={jumpToLatest}
              >
                <Icon name="down" />
              </button>
            )}
            {/* The signs ride with the composer, so they stay on screen while the chat scrolls. */}
            {exported?.chat === here && (
              <p
                className={exported.ok ? "banner" : "banner error"}
                role={exported.ok ? "status" : "alert"}
              >
                {exported.text}
              </p>
            )}
            {state.temporary && (
              // For as long as a temporary chat is open (ADR 0065): what it means, and the way out.
              <p className="banner" role="status">
                {TEMPORARY_SIGN}
                <button type="button" className="link" onClick={() => void keep()}>
                  Keep this chat
                </button>
              </p>
            )}
            {state.browser && !lens.url && !lens.loading && (
              // While Enzo drives the browser for this chat (ADR 0027): where, and how to stop it.
              // Once the lens frame is there (opening or showing the page), its own Stop takes
              // this sign's place.
              <p className="banner browser" role="status">
                {browserSign(state.browser)}
                <button type="button" className="link" onClick={() => void stop()}>
                  Stop
                </button>
              </p>
            )}
            {state.computer && (
              // While Enzo uses the computer for this chat (ADR 0035): which app, and how to stop it.
              <p className="banner browser" role="status">
                {computerSign(state.computer)}
                <button type="button" className="link" onClick={() => void stop()}>
                  Stop
                </button>
              </p>
            )}
            {attached.length > 0 && (
              <ul className="attachments" aria-label="Images to send">
                {attached.map((a) => (
                  <li key={a.key} className={a.image ? "" : "uploading"}>
                    {a.preview ? (
                      <img src={a.preview} alt={a.name || "image"} />
                    ) : (
                      <span>{a.name || "Image"}</span>
                    )}
                    <button
                      type="button"
                      className="remove"
                      aria-label={`Remove ${a.name || "image"}`}
                      onClick={() => remove(a.key)}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {docs.length > 0 && (
              <ul className="documents" aria-label="Documents to send">
                {docs.map((d) => (
                  <li key={d.key} className={d.file ? "" : "uploading"}>
                    <span aria-hidden="true">▤</span> {d.name}
                    <button
                      type="button"
                      className="remove"
                      aria-label={`Remove ${d.name}`}
                      onClick={() => setDocs((all) => all.filter((x) => x.key !== d.key))}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {attached.length > 0 && !canSeeImages(state) && (
              <p className="banner error image-warning" role="alert">
                {CANT_SEE}
              </p>
            )}
            {imageError && (
              <p className="banner error image-warning" role="alert">
                {imageError}
              </p>
            )}
            {commands.length > 0 && (
              <ul className="commands" aria-label="Playbooks">
                {commands.map((p) => (
                  <li key={p.name}>
                    <button type="button" className="ghost" onClick={() => pickPlaybook(p.name)}>
                      <strong>/{p.name}</strong> <span>{p.title}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {matches.length > 0 && (
              <ul className="commands" aria-label="Files">
                {matches.map((f, i) => (
                  <li key={f.path}>
                    <button
                      type="button"
                      className="ghost"
                      aria-current={i === fileIndex ? "true" : undefined}
                      onClick={() => pickFile(f.path)}
                    >
                      <strong>@{f.path}</strong> <span>{f.where}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {waiting.length > 0 && (
              <Waiting
                items={waiting}
                streaming={working}
                onSendNow={() => void stop({ replyOnly: true })}
                onSendAgain={sendAgain}
                onEdit={(id) => void editWaiting(id)}
                onRemove={(id) => void takeBack(id)}
                onReorder={(order) => void reorder(order)}
              />
            )}
            {reply && (
              <div className="reply-chip">
                <span className="corner" aria-hidden="true" />
                <span className="quote-text">{reply}</span>
                <button
                  type="button"
                  className="round small"
                  aria-label="Cancel the reply"
                  onClick={() => setReplyTo(null)}
                >
                  <Icon name="close" />
                </button>
              </div>
            )}
            <div className="composer-row">
              <LensButton lens={lens} attention={state.approvals.length > 0} control={canControl} />
              {lens.controlling && here && (
                <TakeControl client={client} chat={here} onEnd={() => lens.setControlling(false)} />
              )}
              {hinting && (
                <button
                  type="button"
                  className="round example"
                  aria-label="Show another example"
                  onClick={() => setExample((n) => (n + 1) % EXAMPLES.length)}
                >
                  <Icon name="refresh" />
                </button>
              )}
              <form
                className="composer"
                data-filled={filled}
                data-multi={field.multi}
                onSubmit={submit}
              >
                <div className="words">
                  <textarea
                    ref={composer}
                    aria-label="Message"
                    rows={1}
                    value={text}
                    style={{ height: field.height }}
                    placeholder={
                      state.status === "offline"
                        ? "Waiting for Enzo to come back"
                        : state.status === "connecting"
                          ? "Connecting…"
                          : state.status === "streaming"
                            ? roomy
                              ? "Enzo is working… a message now joins this job"
                              : "Add to this job"
                            : busy
                              ? "Enzo is working…"
                              : hinting
                                ? EXAMPLES[example]
                                : roomy
                                  ? "Message Enzo, / for playbooks, @ for files"
                                  : "Message Enzo"
                    }
                    onChange={(e) =>
                      setText(
                        e.target.value,
                        e.target.selectionStart,
                        (e.nativeEvent as InputEvent).inputType,
                      )
                    }
                    onKeyDown={onKeyDown}
                    onPaste={onPaste}
                    disabled={state.status === "offline"}
                  />
                  <textarea
                    ref={measure}
                    className="twin"
                    aria-hidden="true"
                    tabIndex={-1}
                    readOnly
                    rows={1}
                    value={text || " "}
                  />
                </div>
                <div className="tools">
                  <button
                    type="button"
                    className="add-image ghost"
                    aria-label="Add an image or a document"
                    title="Add an image or a document"
                    disabled={state.status === "offline"}
                    onClick={() => picker.current?.click()}
                  >
                    <Icon name="plus" />
                  </button>
                  <input
                    ref={picker}
                    type="file"
                    accept={PICKABLE}
                    multiple
                    hidden
                    aria-label="Image or document file"
                    onChange={(e) => {
                      attach([...(e.target.files ?? [])], "file");
                      e.target.value = "";
                    }}
                  />
                  <VoiceButton
                    client={client}
                    disabled={state.status === "offline"}
                    onText={heard}
                    onError={setImageError}
                    onBusy={setSpeaking}
                  />
                  {working && filled && (
                    <button
                      type="button"
                      className="ghost later"
                      disabled={uploading}
                      title="Send it when Enzo is done"
                      onClick={() => submit(undefined, true)}
                    >
                      Send later
                    </button>
                  )}
                  {(!working || filled) && (
                    <button
                      type="submit"
                      className="send"
                      aria-label={working ? "Add to this job" : "Send"}
                      title={working ? "Add to this job" : undefined}
                      disabled={(busy && !working) || uploading || !filled}
                    >
                      <Icon name="up" />
                    </button>
                  )}
                  {working && (
                    // Ends the reply and the helpers it handed work to; what arrived stays (#46).
                    <button
                      type="button"
                      className="send"
                      aria-label="Stop"
                      onClick={() => void stop()}
                    >
                      <span className="stop-square" aria-hidden="true" />
                    </button>
                  )}
                </div>
              </form>
            </div>
            <small className="meta">
              {formatCost(state.lastCost, state.lastPlan)}
              {state.lastPlan && (
                <>
                  {" · "}
                  <a href={CHATGPT_USAGE_URL} target="_blank" rel="noopener noreferrer">
                    Manage usage
                  </a>
                </>
              )}
            </small>
          </footer>
        </div>
      )}
      {searching && (
        <SearchOverlay
          client={client}
          onClose={() => setSearching(false)}
          onOpenChat={(id) => {
            setSearching(false);
            openThread(id);
          }}
        />
      )}
      {menu && (
        <MessageMenu
          target={menu}
          onClose={() => setMenu(null)}
          onCopy={() => {
            void copyText(menu.text);
            setMenu(null);
          }}
          onReply={() => replyWith(menu.text)}
        />
      )}
      {reader !== null && (
        <Reader text={reader} onClose={() => setReader(null)} onReply={() => replyWith(reader)} />
      )}
    </div>
  );
}

/** The model that gave a reply, live or reopened, as the terminal names it. */
type ChatRow = { at: number; item: ChatItem };

function chatRows(items: readonly ChatItem[]): (ChatRow | { at: number; steps: ChatRow[] })[] {
  const rows: (ChatRow | { at: number; steps: ChatRow[] })[] = [];
  let steps: ChatRow[] = [];
  for (const [at, item] of items.entries()) {
    if (item.role === "step" && item.status === "ok" && item.tool !== "make_panel") {
      steps.push({ at, item });
      continue;
    }
    const first = steps[0];
    if (first && steps.length >= FOLD_STEPS && item.role === "assistant") {
      rows.push({ at: first.at, steps });
    } else {
      rows.push(...steps);
    }
    steps = [];
    rows.push({ at, item });
  }
  return [...rows, ...steps];
}

function answeredBy(item: ChatItem): string | undefined {
  return item.stats?.usage.models.at(-1) ?? item.by;
}

/** Settings or a small dialog over the app. The app behind is inert, Tab stays inside, and
 * Escape, the backdrop or × close it. `page`: it covers the app, over the sky (Settings).
 * `onEscape`: what Escape does instead, one level up (a Settings section goes back to the list). */
function SidePanel({
  label,
  onClose,
  onEscape,
  page = false,
  children,
}: {
  label: string;
  onClose: () => void;
  onEscape?: (() => void) | undefined;
  page?: boolean;
  children: ReactNode;
}) {
  const close = useRef<HTMLButtonElement>(null);
  // Close takes focus once, when the panel opens: a re-render (a choice made in it, a reply
  // streaming behind it) must not pull focus back from where the user is. When the panel
  // closes, focus goes back to what opened it, unless something else took it (Start on an
  // idea puts it in the message box).
  // Read while the panel first renders: effects that run after may move focus elsewhere.
  const [opener] = useState(() => document.activeElement);
  // biome-ignore lint/correctness/useExhaustiveDependencies: once, when the panel opens
  useEffect(() => {
    close.current?.focus();
    return () => {
      const lost = document.activeElement === null || document.activeElement === document.body;
      if (lost && opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") (onEscape ?? onClose)();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, onEscape]);
  return createPortal(
    <div className={page ? "overlay page" : "overlay"}>
      <button
        type="button"
        className="backdrop"
        aria-label={`Close ${label.toLowerCase()}`}
        tabIndex={-1}
        onClick={onClose}
      />
      <div className="panel" role="dialog" aria-modal="true" aria-label={label}>
        <button
          ref={close}
          type="button"
          className="round close"
          aria-label="Close"
          onClick={onClose}
        >
          <Icon name="close" />
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}
