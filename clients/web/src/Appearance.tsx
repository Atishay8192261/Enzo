import { useEffect, useState } from "react";
import { type Appearance, AUTOS, apply, KEY, load, remember, THEMES, TYPES } from "./appearance.ts";

/** The look this device chose, put on the page and kept; "Follow the day" moves with the
 * clock and "Follow my system" with the computer's setting. */
export function useAppearance(): [Appearance, (change: Partial<Appearance>) => void] {
  const [look, setLook] = useState<Appearance>(() => load());
  // A choice made in another open tab shows here too.
  useEffect(() => {
    const follow = (e: StorageEvent) => {
      if (e.key === KEY) setLook(load());
    };
    window.addEventListener("storage", follow);
    return () => window.removeEventListener("storage", follow);
  }, []);
  useEffect(() => {
    apply(look);
    if (look.theme === "day") {
      const timer = setInterval(() => apply(look), 60_000);
      return () => clearInterval(timer);
    }
    if (look.theme === "system" && typeof matchMedia === "function") {
      const query = matchMedia("(prefers-color-scheme: dark)");
      const follow = () => apply(look);
      query.addEventListener("change", follow);
      return () => query.removeEventListener("change", follow);
    }
    return undefined;
  }, [look]);
  return [look, (change) => setLook(remember(change))];
}

/** Themes as small previews in their own colours, then typeface sets in their own type. */
export function AppearancePanel({
  value,
  onChange,
}: {
  value: Appearance;
  onChange: (change: Partial<Appearance>) => void;
}) {
  return (
    <section className="settings appearance" aria-label="Appearance">
      <h2>Appearance</h2>
      <p className="muted">Kept on this device. Every theme works with every typeface.</p>
      <h3>Theme</h3>
      <fieldset className="autos" aria-label="Pick for me">
        {AUTOS.map((a) => (
          <button
            key={a.id}
            type="button"
            aria-pressed={value.theme === a.id}
            className="auto"
            onClick={() => onChange({ theme: a.id })}
          >
            <b>{a.name}</b>
            <small>{a.about}</small>
          </button>
        ))}
      </fieldset>
      <fieldset className="themes" aria-label="Theme">
        {THEMES.map((t) => (
          <button
            key={t.id}
            type="button"
            aria-pressed={value.theme === t.id}
            aria-label={`${t.name}: ${t.about}`}
            title={t.about}
            className="swatch"
            data-theme={t.id}
            onClick={() => onChange({ theme: t.id })}
          >
            <span className="swatch-page" aria-hidden="true">
              <span className="swatch-line strong" />
              <span className="swatch-line" />
              <span className="swatch-chip" />
            </span>
            <span className="swatch-name">{t.name}</span>
          </button>
        ))}
      </fieldset>
      <h3>Typefaces</h3>
      <fieldset className="typesets" aria-label="Typefaces">
        {TYPES.map((t) => (
          <button
            key={t.id}
            type="button"
            aria-pressed={value.type === t.id}
            className="typeset"
            data-type={t.id}
            onClick={() => onChange({ type: t.id })}
          >
            <span className="typeset-sample" aria-hidden="true">
              Ag
            </span>
            <span>
              <b>{t.name}</b>
              <small>{t.about}</small>
            </span>
          </button>
        ))}
      </fieldset>
    </section>
  );
}
