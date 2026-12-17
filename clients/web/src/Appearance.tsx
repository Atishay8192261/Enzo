import { useEffect, useState } from "react";
import { apply, KEY, load, MODES, type Mode, type SkyLook, save, skyFor } from "./appearance.ts";

const NAMES: Record<Mode, string> = { light: "Light", dark: "Dark", auto: "Auto" };

/** The mode this device chose, put on the page and kept, and the sky look it shows now. The
 * hour is checked every minute, so Auto moves with the clock. */
export function useAppearance(): [Mode, SkyLook, (mode: Mode) => void] {
  const [mode, setMode] = useState<Mode>(() => load());
  const [now, setNow] = useState(() => new Date());
  // A choice made in another open tab shows here too.
  useEffect(() => {
    const follow = (e: StorageEvent) => {
      if (e.key === KEY) setMode(load());
    };
    window.addEventListener("storage", follow);
    return () => window.removeEventListener("storage", follow);
  }, []);
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => apply(mode, document.documentElement, now), [mode, now]);
  return [
    mode,
    skyFor(mode, now.getHours()),
    (next) => {
      save(next);
      setMode(next);
    },
  ];
}

export function AppearancePanel({
  value,
  onChange,
}: {
  value: Mode;
  onChange: (mode: Mode) => void;
}) {
  return (
    <section className="settings appearance" aria-label="Appearance">
      <h2>Appearance</h2>
      <p className="muted">Kept on this device. Auto follows the time of day.</p>
      <fieldset className="modes" aria-label="Mode">
        {MODES.map((m) => (
          <button key={m} type="button" aria-pressed={value === m} onClick={() => onChange(m)}>
            {NAMES[m]}
          </button>
        ))}
      </fieldset>
    </section>
  );
}
