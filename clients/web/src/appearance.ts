/**
 * How the web app looks (ADR 0100): Light, Dark or Auto, chosen per device. Auto follows the
 * time of day through the sky: Night is dark, the other looks are light. Light pins the sky
 * to Day, Dark to Night. The colours themselves live only in `look.css`.
 */

export type Mode = "light" | "dark" | "auto";
export type SkyLook = "dawn" | "day" | "sunset" | "night";

export const MODES: readonly Mode[] = ["light", "dark", "auto"];
export const DEFAULT: Mode = "auto";
export const KEY = "enzo.appearance";

/** The sky for an hour of the day (0-23): dawn 5-8, day 8-17, sunset 17-20, night 20-5. */
export function skyAt(hour: number): SkyLook {
  if (hour >= 5 && hour < 8) return "dawn";
  if (hour >= 8 && hour < 17) return "day";
  if (hour >= 17 && hour < 20) return "sunset";
  return "night";
}

/** The sky to show: Light and Dark pin it, Auto follows the hour. */
export function skyFor(mode: Mode, hour: number): SkyLook {
  if (mode === "light") return "day";
  if (mode === "dark") return "night";
  return skyAt(hour);
}

/** What this device chose, or Auto. Any older saved choice (a theme, "system", "day", a
 * typeface set) becomes Auto. Storage can be missing or refuse (private mode): the app still
 * looks right. */
export function load(storage: Pick<Storage, "getItem"> | undefined = safeStorage()): Mode {
  try {
    const raw = storage?.getItem(KEY);
    const mode = raw ? (JSON.parse(raw) as { mode?: unknown } | null)?.mode : undefined;
    return MODES.find((m) => m === mode) ?? DEFAULT;
  } catch {
    return DEFAULT;
  }
}

export function save(
  mode: Mode,
  storage: Pick<Storage, "setItem"> | undefined = safeStorage(),
): void {
  try {
    storage?.setItem(KEY, JSON.stringify({ mode }));
  } catch {
    // Not remembered on this device; it still applies now.
  }
}

/** Put it on the page: the theme for the sky now, and the browser's own controls to match. */
export function apply(
  mode: Mode,
  root: HTMLElement = document.documentElement,
  now: Date = new Date(),
): void {
  const theme = skyFor(mode, now.getHours()) === "night" ? "dark" : "light";
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

function safeStorage(): Storage | undefined {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined;
  }
}
