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

/** The themes, light ones first: each a tint of coloured glass, like the logo (not one light
 * and one dark). */
export const THEMES: readonly Theme[] = [
  { id: "linen", name: "Linen", tone: "light", about: "Warm paper with forest green" },
  { id: "graphite", name: "Graphite", tone: "dark", about: "Charcoal with soft sage" },
  { id: "wobble", name: "Wobble", tone: "light", about: "Pink to indigo glass, like the logo" },
  { id: "lagoon", name: "Lagoon", tone: "light", about: "Aqua and cobalt, a clear pool" },
  { id: "mint", name: "Mint", tone: "light", about: "Mint and deep teal, cool and fresh" },
  { id: "peach", name: "Peach", tone: "light", about: "Apricot and tangerine, warm and sweet" },
  { id: "lime", name: "Lime", tone: "light", about: "Lime and leaf green, a gummy sweet" },
  { id: "lilac", name: "Lilac", tone: "light", about: "Periwinkle and violet, soft and calm" },
  { id: "galaxy", name: "Galaxy", tone: "dark", about: "Deep violet with pink and indigo light" },
  { id: "abyss", name: "Abyss", tone: "dark", about: "Deep sea with aqua glow" },
  { id: "aurora", name: "Aurora", tone: "dark", about: "Night green with mint light" },
  { id: "ember", name: "Ember", tone: "dark", about: "Dark plum with tangerine glow" },
  { id: "grape", name: "Grape", tone: "dark", about: "Midnight purple with magenta glass" },
  { id: "onyx", name: "Onyx", tone: "dark", about: "Black glass with a rainbow edge" },
];

/** Choices that pick a theme for you. */
export const AUTOS = [
  { id: "system", name: "Follow my system", about: "Linen or Graphite, as your computer is set" },
  {
    id: "day",
    name: "Follow the day",
    about: "Wobble by day, Grape in the evening, Galaxy after 10",
  },
] as const;

export interface TypeSet {
  id: string;
  name: string;
  about: string;
}

export const TYPES: readonly TypeSet[] = [
  { id: "editorial", name: "Editorial", about: "Serif headlines and system text" },
  { id: "bubble", name: "Bubble", about: "Fredoka headlines, Nunito text" },
  { id: "puffy", name: "Puffy", about: "DynaPuff headlines, Nunito text" },
  { id: "jelly", name: "Jelly", about: "Baloo headlines, Rubik text" },
  { id: "orbit", name: "Orbit", about: "Wide Unbounded headlines, Rubik text" },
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
  if (choice === "system") return systemDark ? "graphite" : "linen";
  if (choice === "day") {
    if (hour >= 22 || hour < 6) return "galaxy";
    return hour >= 17 ? "grape" : "wobble";
  }
  return known(choice, THEMES) ? choice : "linen";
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
