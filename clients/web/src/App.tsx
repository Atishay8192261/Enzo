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
  DEFAULT_NAME,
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
  type LibraryClient,
  type LoginsClient,
  type MediaClient,
  type MemoryClient,
  mood,
  type PersonaClient,
  type PlaybooksClient,
  type ProjectsClient,
  type QuietClient,
  queuedText,
  reasonOf,
  type SpendingClient,
  STEP_MARK,
  stepLine,
  TEMPORARY_SIGN,
  uncheckedWords,
  useChat,
  userText,
} from "@enzo/chat";
import type { DeliveredFile, FoundFile, ImageSource, Playbook, UploadedImage } from "@enzo/sdk";
import {
  type ClipboardEvent,
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { About } from "./About.tsx";
import { Accounts } from "./Accounts.tsx";
import { AppearancePanel, useAppearance } from "./Appearance.tsx";
import { ApprovalCard, SessionApprovals } from "./Approval.tsx";
import { Cards } from "./Cards.tsx";
import { Connectors } from "./Connectors.tsx";
import { ContextMeter } from "./ContextMeter.tsx";
import { Face } from "./Face.tsx";
import { Feed } from "./Feed.tsx";
import { Files, saveFile } from "./Files.tsx";
import { Fork } from "./Fork.tsx";
import { Goals } from "./Goals.tsx";
import { dateLine, FrontPage, type HomeClient } from "./Home.tsx";
import { Ideas } from "./Ideas.tsx";
import { ImportMemories, RememberedList, SensitiveTopics } from "./Import.tsx";
import { Library } from "./Library.tsx";
import { Logins } from "./Logins.tsx";
import { Markdown } from "./Markdown.tsx";
import { Media } from "./Media.tsx";
import { ModelPicker } from "./ModelPicker.tsx";
import { PersonaPanel } from "./PersonaPanel.tsx";
import { Phone } from "./Phone.tsx";
import { Playbooks } from "./Playbooks.tsx";
import { Projects } from "./Projects.tsx";
import { Quiet } from "./Quiet.tsx";
import { RunningNow } from "./Running.tsx";
import { Settings, type SettingsTab } from "./Settings.tsx";
import { Sky } from "./Sky.tsx";
import { Sources } from "./Sources.tsx";
import { Spending } from "./Spending.tsx";
import { takeHandoff, UpdateBanner, type UpdateClient } from "./Update.tsx";
import { Used } from "./Used.tsx";
import { VoiceButton, type VoiceClient } from "./Voice.tsx";
import {
  Board,
  type BoardClient,
  CHATS_MOST,
  CHATS_PAGE,
  type ChatActions,
  chatName,
  type Place,
  Rail,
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
type Change<T> = T | ((before: T) => T);

/** The side panels over the chat. */
type Panel = "settings" | "library" | "goals" | "feed" | "ideas" | "running" | "fork" | "look";
const PANEL_LABEL: Record<Panel, string> = {
  settings: "Settings",
  look: "Appearance",
  feed: "Feed",
  library: "Library",
  goals: "Goals",
  ideas: "Ideas",
  running: "Running now",
  fork: "Fork",
};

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

export function App({
  client,
}: {
  client: ChatClient &
    ApprovalsClient &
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
    HomeClient &
    BoardClient &
    VoiceClient &
    UpdateClient;
}) {
  // Back from a reload onto a new Enzo (ADR 0054): this tab's chat, and its unsent words.
  const [handoff] = useState(() => {
    const h = takeHandoff();
    if (h?.chat) browserMemory.set(h.chat);
    return h;
  });
  const chat = useChat(client, browserMemory, "web");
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
  const { queued, sendOrQueue, unqueue } = chat;
  // Each chat keeps its own unsent draft: opening another chat (from the feed) never carries
  // the words or files into it, and coming back finds them. An upload finishes into the draft
  // of the chat it started in (it holds the setters of the moment it started).
  // Words handed over before the first chat opened belong to it (see `opened` below).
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
  // The chats the user left, newest last, so Back reaches each one and the draft left there.
  const [trail, setTrail] = useState<string[]>([]);
  // Never the chat on screen: the user may have reopened it from the list instead of with Back.
  let behind = trail;
  while (here && behind.at(-1) === here) behind = behind.slice(0, -1);
  const leave = (open: () => Promise<unknown>) => {
    if (here && !blank) setTrail((left) => [...left, here]);
    void open();
  };
  // The main chat is never kept for a new one, blank or not: the message would start it instead.
  const startNew = () => {
    if (blank && !state.temporary && !state.pinned) setTypeNext((n) => n + 1);
    else leave(newChat);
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
  const nextKey = useRef(0);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [mode, sky, setMode] = useAppearance();
  // The name the user gave Enzo (ADR 0081): the top bar and the rail use it.
  const [name, setName] = useState(DEFAULT_NAME);
  useEffect(() => {
    if (state.online)
      client.persona().then(
        (p) => setName(p.name),
        () => {},
      );
  }, [client, state.online]);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("Accounts");
  /** Settings on the tab last used, or on a given one ("Connect an account" opens Accounts). */
  const openSettings = (tab?: SettingsTab) => {
    if (tab) setSettingsTab(tab);
    setPanel("settings");
  };
  // The front page reads its parts again once a panel closes: an idea dismissed or a goal closed
  // there must not stay on the desk. Counted during render, so it holds however the panel closed.
  const [shown, setShown] = useState(panel);
  const [deskRead, setDeskRead] = useState(0);
  if (shown !== panel) {
    setShown(panel);
    if (panel === null) setDeskRead((n) => n + 1);
  }
  const [unread, setUnread] = useState(0);
  const countFeed = useCallback(() => {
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
          for await (const _event of client.events(stop.signal, countFeed)) countFeed();
        } catch {
          // the gateway is down or restarting: try again below
        }
        await new Promise((resolve) => setTimeout(resolve, FEED_RETRY_MS));
      }
    })();
    return () => stop.abort();
  }, [client, countFeed]);
  const composer = useRef<HTMLTextAreaElement>(null);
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
  // Wide windows get the Workbench (ADR 0067 #11): chats on the left, the board on the right.
  const wide = useWide();
  // On a phone the message box is narrow: a long hint would wrap and make the box taller.
  const roomy = useMedia(ROOMY);
  // The chat list: more on request, read again after each change made from it.
  const [listed, setListed] = useState(CHATS_PAGE);
  const [changed, setChanged] = useState(0);
  // A kept temporary chat joins the list: its keep is part of what the list depends on.
  const chats = useChats(
    client,
    `${here} ${state.status} ${state.temporary} ${unread} ${changed}`,
    listed,
  );
  // Narrow windows keep the chats and places in a drawer. It is modal: it takes the focus,
  // the page behind it is inert, and closing it gives the focus back to ☰.
  const [drawer, setDrawer] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const drawerClose = useRef<HTMLButtonElement>(null);
  // ☰ sits in the inert page until the drawer is gone: the focus goes back after the render.
  const refocus = useRef(false);
  const closeDrawer = () => {
    refocus.current = true;
    setDrawer(false);
  };
  const modal = drawer && !wide;
  useEffect(() => {
    if (!modal) {
      if (refocus.current) menuButton.current?.focus();
      refocus.current = false;
      return;
    }
    drawerClose.current?.focus();
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      refocus.current = true;
      setDrawer(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [modal]);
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
  /** Closes the drawer, then does what was picked in it. */
  const picked =
    <A extends unknown[]>(act: (...args: A) => void) =>
    (...args: A) => {
      setDrawer(false);
      act(...args);
    };
  const places: Place[] = [
    {
      key: "feed",
      label: "Feed",
      count: unread > 0 ? `${unread} new` : undefined,
      onClick: picked(() => setPanel("feed")),
    },
    { key: "library", label: "Library", onClick: picked(() => setPanel("library")) },
    { key: "ideas", label: "Ideas", onClick: picked(() => setPanel("ideas")) },
    { key: "goals", label: "Goals", onClick: picked(() => setPanel("goals")) },
    { key: "running", label: "Running now", onClick: picked(() => setPanel("running")) },
    { key: "look", label: "Look", onClick: picked(() => setPanel("look")) },
    { key: "settings", label: "Settings", onClick: picked(() => openSettings()) },
  ];
  const openMain = () => leave(async () => openChat(await client.mainChat()));
  // Stable, so the search box searches again only when its words change.
  const searchChats = useCallback((q: string) => client.searchConversations(q), [client]);
  const busy = state.status !== "ready";
  const nothingConnected = state.brains.length > 0 && !state.brains.some((b) => b.available);
  const empty = state.items.length === 0 && !state.draft && state.approvals.length === 0;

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
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const images = attached.flatMap((a) => (a.image ? [{ image: a.image }] : []));
    const files = docs.flatMap((d) => (d.file ? [d.file] : []));
    const value = text.trim();
    // While Enzo replies, the message waits and goes when the reply ends (ADR 0060).
    const waits = state.status === "streaming";
    if ((!value && images.length === 0 && files.length === 0) || (busy && !waits) || uploading)
      return;
    setText("");
    for (const a of attached) if (a.preview) URL.revokeObjectURL(a.preview);
    setAttached([]);
    setDocs([]);
    const leading = text.length - text.trimStart().length;
    sendOrQueue({
      text: value,
      chosen: chosen.map((reference) => ({ ...reference, at: reference.at - leading })),
      documents: files,
      images,
    });
  };

  const editWaiting = () => {
    const back = unqueue();
    if (!back) return;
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
    setImageError(null);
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
  const onDrop = (e: DragEvent<HTMLFormElement>) => {
    const files = [...e.dataTransfer.files];
    if (files.length === 0) return;
    e.preventDefault();
    attach(files, "file");
  };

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

  // The gateway wants a token (ADR 0097): this browser has no sign-in cookie yet. `enzo web` gives it.
  if (state.status === "offline" && state.error?.includes("HTTP 401")) {
    return (
      <p className="center" role="alert">
        Open Enzo from your terminal: <code>enzo web</code>
      </p>
    );
  }

  const renderItem = (item: ChatItem, i: number) => (
    // biome-ignore lint/suspicious/noArrayIndexKey: the transcript only ever appends
    <li key={i} className={item.role}>
      {item.role === "assistant" && <img className="avatar" src="/enzo.svg" alt="" />}
      <div className="body">
        {item.role === "step" ? (
          <>
            <span className={`mark ${item.status ?? "ok"}`} aria-hidden="true">
              {STEP_MARK[item.status ?? "ok"]}
            </span>{" "}
            {stepLine(item)}
          </>
        ) : item.failure === "not_connected" ? (
          <>
            No model account is connected yet.{" "}
            <button type="button" className="link" onClick={() => openSettings("Accounts")}>
              Open Settings
            </button>{" "}
            to connect your ChatGPT plan, Anthropic, OpenAI, xAI or Moonshot.
          </>
        ) : item.role === "user" ? (
          userText(item)
        ) : item.role === "assistant" ? (
          <Markdown text={item.text} />
        ) : (
          item.text
        )}
        {item.unsent && <small className="unsent"> Not sent</small>}
        {item.sources && item.sources.length > 0 && <Sources sources={item.sources} />}
        {item.used && <Used used={item.used} />}
        {fallbackWords(item.stats?.usage) && (
          <small className="by">{fallbackWords(item.stats?.usage)}</small>
        )}
        {item.offer === "stop" && (
          <>
            {" "}
            <button type="button" className="link" onClick={() => void stop()}>
              Stop it
            </button>
          </>
        )}
        {item.cards && item.cards.length > 0 && <Cards cards={item.cards} onChoose={suggest} />}
        {item.unchecked && item.unchecked.length > 0 && (
          <p className="unchecked">{uncheckedWords(item.unchecked)}</p>
        )}
        {item.files && item.files.length > 0 && <Files files={item.files} client={client} />}
        {answeredBy(item) && <small className="by">{answeredBy(item)}</small>}
      </div>
    </li>
  );

  return (
    // An open side panel is modal: it sits outside the app (a portal), and the app is inert.
    <div className={wide ? "app workspace workbench" : "app workspace"} inert={panel !== null}>
      <Sky look={sky} />
      <UpdateBanner client={client} leaving={() => ({ chat: here || null, text })} />
      {(wide || drawer) && (
        <>
          {!wide && (
            <button
              type="button"
              className="drawer-backdrop"
              aria-label="Close chats"
              tabIndex={-1}
              onClick={closeDrawer}
            />
          )}
          <Rail
            className={wide ? undefined : "drawer"}
            chats={chats}
            here={here}
            temporary={state.temporary}
            busy={busy}
            places={places}
            more={chats.length >= listed && listed < CHATS_MOST}
            capped={chats.length >= CHATS_MOST}
            onMore={() => setListed((n) => n + CHATS_PAGE)}
            onOpen={picked((id: string) => id !== here && leave(() => openChat(id)))}
            onNew={picked(startNew)}
            onTemporary={picked(() => leave(() => newChat({ temporary: true })))}
            onMain={picked(openMain)}
            actions={actions}
            search={searchChats}
          >
            <div className="brand">
              <img className="logo" src="/enzo.svg" alt="" />
              <h1>{name}</h1>
              {!wide && (
                <button
                  type="button"
                  ref={drawerClose}
                  className="ghost drawer-close"
                  aria-label="Close chats"
                  onClick={closeDrawer}
                >
                  ✕
                </button>
              )}
            </div>
          </Rail>
        </>
      )}
      <div ref={stage} className="stage" inert={modal}>
        <header className="topbar">
          {wide ? (
            <div className="who">
              <Face mood={mood(state)} name={name} />
              <h2 className="chat-title">
                {chatName(
                  chats.find((c) => c.id === here),
                  state.temporary,
                  state.items.find((item) => item.role === "user")?.text,
                )}
              </h2>
            </div>
          ) : (
            <div className="brand">
              <button
                type="button"
                ref={menuButton}
                className="ghost menu-button"
                aria-label="Chats"
                aria-expanded={drawer}
                onClick={() => setDrawer(true)}
              >
                ☰
                {unread > 0 && (
                  <span className="badge" aria-hidden="true">
                    {unread}
                  </span>
                )}
              </button>
              <img className="logo" src="/enzo.svg" alt="" />
              <h1>{name}</h1>
              <Face mood={mood(state)} name={name} />
            </div>
          )}
          <div className="actions">
            {behind.length > 0 && (
              <button
                type="button"
                className="ghost"
                disabled={busy}
                onClick={back}
                aria-label="Back to the previous chat"
              >
                <span className="wide">← Back</span>
                <span className="narrow" aria-hidden="true">
                  ←
                </span>
              </button>
            )}
            <ModelPicker
              brains={state.brains}
              value={state.brain}
              disabled={busy}
              onChange={(choice) => void chooseBrain(choice)}
            />
            {state.context && <ContextMeter use={state.context} />}
            {here && !empty && (
              <button
                type="button"
                className="ghost"
                disabled={busy}
                onClick={() => setPanel("fork")}
                aria-label="Fork this chat"
              >
                <span className="wide">Fork</span>
                <span className="narrow" aria-hidden="true">
                  ⑂
                </span>
              </button>
            )}
            {here && !empty && (
              <button
                type="button"
                className="ghost"
                onClick={() => void exportChat()}
                aria-label="Export this chat"
              >
                <span className="wide">Export</span>
                <span className="narrow" aria-hidden="true">
                  ⇩
                </span>
              </button>
            )}
            {!wide && (
              <button type="button" className="ghost" disabled={busy} onClick={startNew}>
                New chat
              </button>
            )}
          </div>
        </header>

        {panel && (
          <SidePanel
            label={PANEL_LABEL[panel]}
            key={panel}
            onClose={() => setPanel(null)}
            fallback={menuButton}
          >
            {panel === "look" && (
              <>
                <AppearancePanel value={mode} onChange={setMode} />
                <PersonaPanel client={client} onChange={(p) => setName(p.name)} />
              </>
            )}
            {panel === "settings" && (
              <Settings
                tab={settingsTab}
                onTab={setSettingsTab}
                section={(tab) =>
                  ({
                    Accounts: <Accounts client={client} onChange={() => void refreshBrains()} />,
                    "About you": <About client={client} />,
                    Connectors: <Connectors client={client} />,
                    Memories: (
                      <>
                        <SensitiveTopics client={client} />
                        <RememberedList client={client} />
                        <ImportMemories client={client} />
                      </>
                    ),
                    Spending: <Spending client={client} />,
                    "Quiet hours": <Quiet client={client} />,
                    Phone: <Phone client={client} />,
                    Logins: <Logins client={client} />,
                    "Images and videos": <Media client={client} />,
                    "Code projects": <Projects client={client} />,
                    Playbooks: <Playbooks client={client} />,
                  })[tab]
                }
              />
            )}
            {panel === "feed" && (
              <Feed
                client={client}
                onSeen={setUnread}
                onOpen={(id) => {
                  setPanel(null);
                  // The chat already open is read again (what arrived since shows), with no step back.
                  if (id === here) void openChat(id);
                  else leave(() => openChat(id));
                }}
              />
            )}
            {panel === "fork" && here && (
              <Fork
                client={client}
                chat={here}
                onForked={(id) => {
                  setPanel(null);
                  leave(() => openChat(id));
                }}
              />
            )}
            {panel === "library" && <Library client={client} />}
            {panel === "goals" && <Goals client={client} />}
            {panel === "running" && <RunningNow client={client} />}
            {panel === "ideas" && (
              <Ideas
                client={client}
                onStart={async (idea) => {
                  // A new chat with the idea in the message box, to read, change and send.
                  const id = await newChat();
                  if (id === null) return false; // the idea stays open, to try again
                  if (here && !blank) setTrail((left) => [...left, here]);
                  setPanel(null);
                  setDrafts((all) => ({ ...all, [id]: { ...BLANK, text: idea } }));
                  setTypeNext((n) => n + 1);
                  return true;
                }}
              />
            )}
          </SidePanel>
        )}

        <main className="conversation">
          {state.status === "connecting" && (
            <p className="center muted" role="status">
              Connecting…
            </p>
          )}
          {state.status === "offline" && (
            <p className="banner error" role="alert">
              Gateway unreachable: {state.error}
            </p>
          )}

          {empty && state.status !== "offline" && state.status !== "connecting" && (
            <section className="welcome" aria-label="Welcome">
              <header className="welcome-header">
                <div>
                  <p className="dateline">{dateLine()}</p>
                  <h2>Workspace</h2>
                </div>
                <img className="hero-mark" src="/enzo.svg" alt="" />
              </header>
              {nothingConnected ? (
                <div className="connect-card">
                  <p>Connect a model account to start. Your ChatGPT plan works, no key needed.</p>
                  <button
                    type="button"
                    className="primary"
                    onClick={() => openSettings("Accounts")}
                  >
                    Connect an account
                  </button>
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
              {!nothingConnected && (
                <>
                  <nav className="workspace-shortcuts" aria-label="Workspace shortcuts">
                    <button type="button" onClick={() => openSettings("Code projects")}>
                      Open projects <span aria-hidden="true">↗</span>
                    </button>
                    <button type="button" onClick={() => setPanel("running")}>
                      Running tasks <span aria-hidden="true">↗</span>
                    </button>
                    <button type="button" onClick={() => setPanel("feed")}>
                      Activity feed <span aria-hidden="true">↗</span>
                    </button>
                  </nav>
                  <FrontPage
                    client={client}
                    fresh={deskRead}
                    onOpenChat={(id) => leave(() => openChat(id))}
                    onWrite={write}
                  />
                </>
              )}
            </section>
          )}

          <ol className="items" aria-label="Conversation">
            {chatRows(state.items).map((row) =>
              "item" in row ? (
                renderItem(row.item, row.at)
              ) : (
                <li className="activity-run" key={`${here}-activity-${row.at}`}>
                  <details>
                    <summary>{row.steps.length} completed steps</summary>
                    <ol>{row.steps.map(({ item, at }) => renderItem(item, at))}</ol>
                  </details>
                </li>
              ),
            )}
            {state.draft && (
              <li className="assistant draft">
                <img className="avatar" src="/enzo.svg" alt="" />
                <div className="body">
                  <Markdown text={state.draft} />
                </div>
              </li>
            )}
            {state.status === "streaming" && !state.draft && state.working === 0 && (
              <li className="notice working" aria-hidden="true">
                <span className="dots" />
              </li>
            )}
          </ol>

          {state.approvals.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              busy={deciding.includes(a.id)}
              onDecide={(yes, session) => void decide(a.id, yes, session)}
            />
          ))}
          {!wide && (
            <SessionApprovals client={client} chat={state.conversationId} version={state.items} />
          )}

          {state.error && state.status !== "offline" && (
            <p className="banner error" role="alert">
              {state.error}
            </p>
          )}
          <div ref={end} className="end" />
        </main>

        <footer className="dock">
          {showLatest && !empty && (
            <button type="button" className="jump-latest" onClick={jumpToLatest}>
              <span aria-hidden="true">↓</span> Latest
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
          {state.browser && (
            // While Enzo drives the browser for this chat (ADR 0027): where, and how to stop it.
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
          {queued && (
            <div className="waiting" role="status">
              <span>
                Waiting to send: <em>{queuedText(queued)}</em>
              </span>
              <span className="actions">
                <button type="button" className="ghost" onClick={editWaiting}>
                  Edit
                </button>
                <button type="button" className="ghost" onClick={() => void stop()}>
                  Send now
                </button>
              </span>
            </div>
          )}
          <form
            className="composer"
            onSubmit={submit}
            onDragOver={(e) => e.preventDefault()}
            onDrop={onDrop}
          >
            <button
              type="button"
              className="add-image ghost"
              aria-label="Add an image or a document"
              title="Add an image or a document"
              disabled={state.status === "offline"}
              onClick={() => picker.current?.click()}
            >
              +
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
            <textarea
              ref={composer}
              aria-label="Message"
              rows={1}
              value={text}
              placeholder={
                state.status === "streaming"
                  ? roomy
                    ? "Enzo is working… a message now waits until it's done"
                    : "Waits until Enzo is done"
                  : busy
                    ? "Enzo is working…"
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
            {state.status === "streaming" ? (
              // While Enzo writes, the send button becomes Stop (#46); what arrived stays.
              <button type="button" className="send" aria-label="Stop" onClick={() => void stop()}>
                ■
              </button>
            ) : (
              <button
                type="submit"
                className="send"
                aria-label="Send"
                disabled={
                  busy || uploading || (!text.trim() && attached.length === 0 && docs.length === 0)
                }
              >
                ↑
              </button>
            )}
          </form>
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
      {wide && (
        <Board
          client={client}
          chat={state.conversationId}
          waiting={state.approvals.length}
          files={[
            // A file edited again is one row, with what its latest reply said about it.
            ...new Map(
              state.items.flatMap((item) => item.files ?? []).map((f) => [f.path, f]),
            ).values(),
          ]}
          version={state.items}
          onShowWaiting={() =>
            document.querySelector(".conversation .approval")?.scrollIntoView?.({ block: "center" })
          }
          onOpenChat={(id) => leave(() => openChat(id))}
          working={busy}
        />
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
    if (item.role === "step" && item.status === "ok") {
      steps.push({ at, item });
      continue;
    }
    const first = steps[0];
    if (first && steps.length >= 4 && item.role === "assistant") {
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

/** A side panel over the chat. Escape or the backdrop closes it. */
function SidePanel({
  label,
  onClose,
  fallback,
  children,
}: {
  label: string;
  onClose: () => void;
  /** Where focus goes when what opened the panel is gone (a place picked in the closed drawer). */
  fallback: RefObject<HTMLElement | null>;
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
      if (!lost) return;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
      else fallback.current?.focus();
    };
  }, []);
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return createPortal(
    <div className="overlay">
      <button
        type="button"
        className="backdrop"
        aria-label={`Close ${label.toLowerCase()}`}
        tabIndex={-1}
        onClick={onClose}
      />
      <div className="panel" role="dialog" aria-modal="true" aria-label={label}>
        <button ref={close} type="button" className="close ghost" onClick={onClose}>
          Close
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}
