import { localZone, type SpendingClient, spendWords } from "@enzo/chat";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "./Shell.tsx";

/** The rows of Settings, in groups, in the order the first page shows them. */
export const SETTINGS_GROUPS = [
  ["Accounts", "Connections", "Phone"],
  ["Enzo", "About you", "Memories", "Deleted chats"],
  ["Quiet hours", "Spending", "Images and videos"],
  ["Scheduled tasks", "Code projects", "Playbooks"],
  ["Appearance", "About Enzo"],
] as const;
export type SettingsSection = (typeof SETTINGS_GROUPS)[number][number];

const ICONS: Record<SettingsSection, IconName> = {
  Accounts: "user",
  Connections: "link",
  Phone: "phone",
  Enzo: "spark",
  "About you": "card",
  Memories: "layers",
  "Deleted chats": "trash",
  "Quiet hours": "moon",
  Spending: "coin",
  "Images and videos": "image",
  "Scheduled tasks": "clock",
  "Code projects": "code",
  Playbooks: "list",
  Appearance: "sun",
  "About Enzo": "info",
};

/** Other words people use for what each section holds, so a search finds it (the reference app's Search settings). */
export const SETTINGS_WORDS: Record<SettingsSection, readonly string[]> = {
  Accounts: [
    "model",
    "API key",
    "key",
    "Claude",
    "Anthropic",
    "ChatGPT",
    "OpenAI",
    "Gemini",
    "Google sign-in",
    "sign in",
  ],
  Connections: [
    "connector",
    "Gmail",
    "email",
    "calendar",
    "Drive",
    "GitHub",
    "Slack",
    "MCP",
    "connector key",
    "login",
    "password",
    "website",
  ],
  Phone: ["text", "SMS", "message", "notifications"],
  Enzo: ["persona", "character", "voice", "tone", "personality"],
  "About you": ["preferences", "instructions", "how I like answers", "custom instructions"],
  Memories: ["memory", "remember", "forget", "sensitive", "import"],
  "Deleted chats": ["trash", "delete forever", "empty trash", "restore", "bring back"],
  "Quiet hours": ["do not disturb", "notifications", "night", "sleep"],
  Spending: ["cost", "usage", "budget", "price", "money", "limit"],
  "Images and videos": ["image", "picture", "video", "generate", "daily limit"],
  "Scheduled tasks": ["reminder", "schedule", "recurring", "every day", "brief", "cancel", "runs"],
  "Code projects": ["code", "repository", "repo", "folder", "terminal"],
  Playbooks: ["skills", "shortcuts", "slash", "routine"],
  Appearance: ["theme", "dark mode", "light mode", "sky", "look"],
  "About Enzo": ["version", "update", "new version"],
};

/** The sections a search finds, each with the word that matched when it was not the name. */
export function searchSettings(query: string): { name: SettingsSection; via: string | null }[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const found: { name: SettingsSection; via: string | null }[] = [];
  for (const name of SETTINGS_GROUPS.flat()) {
    if (name.toLowerCase().includes(q)) found.push({ name, via: null });
    else {
      const word = SETTINGS_WORDS[name].find((w) => w.toLowerCase().includes(q));
      if (word) found.push({ name, via: word });
    }
  }
  return found;
}

/**
 * Settings (ADR 0074, ADR 0100): the first page lists the sections in glass groups; a row opens
 * its section on a page of its own, with a back button. Only the open section loads.
 */
export function Settings({
  section,
  onSection,
  version,
  update,
  content,
  spending,
}: {
  section: SettingsSection | null;
  onSection: (section: SettingsSection | null) => void;
  /** Enzo's version, when the gateway told it. */
  version: string | null;
  /** The "New version" card, when an update is out. */
  update: ReactNode;
  /** The parts of one section, each shown in its own glass group. */
  content: (section: SettingsSection) => ReactNode[];
  /** With it, the header says what Enzo spent this week and opens Spending (ADR 0110). */
  spending?: SpendingClient;
}) {
  // Going into a section and back keeps the keyboard's place: its button is gone from the page.
  const shown = useRef(section);
  useEffect(() => {
    const left = shown.current;
    if (left === section) return;
    shown.current = section;
    document
      .querySelector<HTMLElement>(
        section
          ? ".settings-page .settings-head button"
          : `.settings-page [data-section="${left}"]`,
      )
      ?.focus();
  }, [section]);
  if (section) {
    return (
      <div className="settings-page" key={section}>
        <header className="settings-head">
          <button
            type="button"
            className="round"
            aria-label="Back to Settings"
            onClick={() => onSection(null)}
          >
            <Icon name="back" />
          </button>
          <h2 className="settings-title">{section}</h2>
        </header>
        {content(section).map((part, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the parts of a section never reorder
          <div className="group settings-body" key={i}>
            {part}
          </div>
        ))}
      </div>
    );
  }
  return (
    <SettingsHome onSection={onSection} version={version} update={update} spending={spending} />
  );
}

/**
 * What Enzo spent in the last 7 days, read each time the first page opens: the reference app keeps usage in
 * the avatar menu, so the cost is one glance away, not three taps (ADR 0110). Null until read,
 * and when it can't be (the Spending page says why).
 */
export function useWeekSpend(client?: SpendingClient): string | null {
  const [words, setWords] = useState<string | null>(null);
  useEffect(() => {
    if (!client) return;
    let live = true;
    client.spending(localZone() ?? "UTC").then(
      (r) =>
        live &&
        setWords(
          r.week.calls === 0 ? "Nothing spent this week" : `This week: ${spendWords(r.week)}`,
        ),
      () => live && setWords(null),
    );
    return () => {
      live = false;
    };
  }, [client]);
  return words;
}

function SettingsHome({
  onSection,
  version,
  update,
  spending,
}: {
  onSection: (section: SettingsSection) => void;
  version: string | null;
  update: ReactNode;
  spending?: SpendingClient | undefined;
}) {
  const spent = useWeekSpend(spending);
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");
  const found = searchSettings(query);
  const stop = () => {
    setSearching(false);
    setQuery("");
  };
  const row = (name: SettingsSection, via: string | null = null) => (
    <li key={name}>
      <button type="button" className="row" data-section={name} onClick={() => onSection(name)}>
        <Icon name={ICONS[name]} />
        <span>
          {name}
          {via && <small className="row-via">{via}</small>}
        </span>
        <Icon name="forward" />
      </button>
    </li>
  );
  return (
    <div className="settings-page">
      <header className="settings-head first">
        <span className="settings-mark" aria-hidden="true">
          E
        </span>
        <div className="settings-who">
          <h2 className="settings-title">Settings</h2>
          <p className="caption">{version ? `Enzo ${version}` : "Enzo"}</p>
          {spent && (
            <button
              type="button"
              className="caption settings-spent"
              aria-label={`${spent}. Open Spending`}
              onClick={() => onSection("Spending")}
            >
              {spent}
            </button>
          )}
        </div>
        {!searching && (
          <button
            type="button"
            className="round"
            aria-label="Search settings"
            onClick={() => setSearching(true)}
          >
            <Icon name="search" />
          </button>
        )}
      </header>
      {searching && (
        <form
          className="settings-search"
          onSubmit={(e) => {
            e.preventDefault();
            const first = found[0];
            if (first) onSection(first.name);
          }}
        >
          <Icon name="search" />
          <input
            // biome-ignore lint/a11y/noAutofocus: the field opens because the user asked to search
            autoFocus
            type="search"
            aria-label="Search settings"
            placeholder="Search settings"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation(); // Escape closes the search, not Settings
                stop();
              }
            }}
          />
          <button type="button" className="link" onClick={stop}>
            Cancel
          </button>
        </form>
      )}
      {searching && query.trim() ? (
        found.length > 0 ? (
          <ul className="group rows" aria-label="Matching settings">
            {found.map((f) => row(f.name, f.via))}
          </ul>
        ) : (
          <p className="muted settings-none" role="status">
            No setting matches “{query.trim()}”.
          </p>
        )
      ) : (
        <>
          {update}
          {SETTINGS_GROUPS.map((group) => (
            <ul className="group rows" key={group[0]}>
              {group.map((name) => row(name))}
            </ul>
          ))}
        </>
      )}
    </div>
  );
}

/** About Enzo: the version, and the update card when a newer one is out. */
export function AboutEnzo({
  version,
  card,
  upToDate,
}: {
  version: string | null;
  card: ReactNode;
  upToDate: boolean;
}) {
  return (
    <section className="settings" aria-label="About Enzo">
      <p>{version ? `Enzo ${version}` : "Enzo"}</p>
      {card}
      {upToDate && <p className="muted">This is the newest Enzo.</p>}
    </section>
  );
}
