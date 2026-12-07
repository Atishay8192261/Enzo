/**
 * How the web app looks (ADR 0067): a colour theme and a typeface set, chosen per device.
 *
 * Each theme's colours live only in `themes.css`, as tokens under `[data-theme="…"]`; code
 * knows only names. A preview is an element with that attribute: it shows the real colours.
 */

export type Tone = "light" | "dark";

export interface Theme {
  id: string;
  name: string;
  tone: Tone;
  /** Its mood, in a few words. */
  about: string;
}

/** The themes, light ones first, each a tone of its own (not one light and one dark). */
export const THEMES: readonly Theme[] = [
  { id: "paper", name: "Paper", tone: "light", about: "Warm paper, black ink, a red pen" },
  { id: "linen", name: "Linen", tone: "light", about: "Sepia pages and rust" },
  { id: "sage", name: "Sage", tone: "light", about: "Pale green, deep forest ink" },
  { id: "rose", name: "Rose", tone: "light", about: "Blush pink with a cobalt pen" },
  { id: "mist", name: "Mist", tone: "light", about: "Cool grey-blue, crisp navy" },
  { id: "bone", name: "Bone", tone: "light", about: "Instrument bone with signal orange" },
  { id: "plum", name: "Plum", tone: "dark", about: "Evening aubergine and peach" },
  { id: "night", name: "Night", tone: "dark", about: "Blue-black with a coral lamp" },
  { id: "graphite", name: "Graphite", tone: "dark", about: "Charcoal and hot orange" },
  { id: "forest", name: "Forest", tone: "dark", about: "Deep green with lime" },
  { id: "ocean", name: "Ocean", tone: "dark", about: "Deep sea and aqua" },
  { id: "ink", name: "Ink", tone: "dark", about: "Pure black, one bright signal" },
];

/** Choices that pick a theme for you. */
export const AUTOS = [
  { id: "system", name: "Follow my system", about: "Paper or Night, as your computer is set" },
  {
    id: "day",
    name: "Follow the day",
    about: "Paper by day, Plum in the evening, Night after 10",
  },
] as const;

export interface TypeSet {
  id: string;
  name: string;
  about: string;
}

export const TYPES: readonly TypeSet[] = [
  { id: "editorial", name: "Editorial", about: "Newsreader headlines, Instrument Sans text" },
  { id: "modern", name: "Modern", about: "Geist throughout, Geist Mono for details" },
  { id: "technical", name: "Technical", about: "Archivo with JetBrains Mono labels" },
  { id: "soft", name: "Soft", about: "Fraunces headlines, Hanken Grotesk text" },
];

export interface Appearance {
  /** A theme's id, or "system" / "day". */
  theme: string;
  type: string;
}

export const DEFAULT: Appearance = { theme: "system", type: "editorial" };
export const KEY = "enzo.appearance";

const known = (id: unknown, among: readonly { id: string }[]): id is string =>
  typeof id === "string" && among.some((t) => t.id === id);

/** The theme to show now: a fixed one as is; "system" by the computer's setting; "day" by
 * the hour (evening 17:00–21:59, night 22:00–05:59). */
export function themeNow(choice: string, hour: number, systemDark: boolean): string {
  if (choice === "system") return systemDark ? "night" : "paper";
  if (choice === "day") {
    if (hour >= 22 || hour < 6) return "night";
    return hour >= 17 ? "plum" : "paper";
  }
  return known(choice, THEMES) ? choice : "paper";
}

/** What this device chose, or the default. Storage can be missing or refuse (private mode):
 * the app still looks right. */
export function load(storage: Pick<Storage, "getItem"> | undefined = safeStorage()): Appearance {
  try {
    const raw = storage?.getItem(KEY);
    const saved = raw ? (JSON.parse(raw) as Partial<Appearance>) : {};
    const theme =
      known(saved.theme, THEMES) || known(saved.theme, AUTOS) ? saved.theme : DEFAULT.theme;
    return { theme, type: known(saved.type, TYPES) ? saved.type : DEFAULT.type };
  } catch {
    return DEFAULT;
  }
}

export function save(
  appearance: Appearance,
  storage: Pick<Storage, "setItem"> | undefined = safeStorage(),
): void {
  try {
    storage?.setItem(KEY, JSON.stringify(appearance));
  } catch {
    // Not remembered on this device; it still applies now.
  }
}

/** One choice changed: kept merged into what this device has now, not into this tab's copy,
 * so a choice made in another open tab is never written back over. */
export function remember(
  change: Partial<Appearance>,
  storage: Pick<Storage, "getItem" | "setItem"> | undefined = safeStorage(),
): Appearance {
  const next = { ...load(storage), ...change };
  save(next, storage);
  return next;
}

/** Put it on the page: the theme to show now, its tone (for the browser's own controls) and
 * the typefaces. */
export function apply(
  appearance: Appearance,
  root: HTMLElement = document.documentElement,
  now: Date = new Date(),
  systemDark: boolean = prefersDark(),
): void {
  const theme = themeNow(appearance.theme, now.getHours(), systemDark);
  root.dataset.theme = theme;
  root.dataset.type = appearance.type;
  const tone = THEMES.find((t) => t.id === theme)?.tone ?? "light";
  root.style.colorScheme = tone;
  // Rules that differ on dark (the account brands' own buttons) follow the theme, not the system.
  root.dataset.tone = tone;
}

export function prefersDark(): boolean {
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;
}

function safeStorage(): Storage | undefined {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined;
  }
}
