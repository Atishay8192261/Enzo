import { type KeyboardEvent, type ReactNode, useEffect, useRef } from "react";
import { useMedia } from "./Workbench.tsx";

/** The sections of Settings, in the order the tabs show them. */
export const SETTINGS_TABS = [
  "Accounts",
  "About you",
  "Connectors",
  "Memories",
  "Spending",
  "Quiet hours",
  "Phone",
  "Logins",
  "Images and videos",
  "Code projects",
  "Playbooks",
] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number];

/**
 * Settings, one section at a time (ADR 0074). Only the selected section loads.
 * The tabs sit beside the content on wide screens and above it on narrow screens.
 */
export function Settings({
  tab,
  onTab,
  section,
}: {
  tab: SettingsTab;
  onTab: (tab: SettingsTab) => void;
  section: (tab: SettingsTab) => ReactNode;
}) {
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const vertical = useMedia("(min-width: 760px)");
  useEffect(() => {
    tabs.current[SETTINGS_TABS.indexOf(tab)]?.scrollIntoView?.({
      block: "nearest",
      inline: "nearest",
    });
  }, [tab]);
  const go = (to: number) => {
    const next = SETTINGS_TABS[(to + SETTINGS_TABS.length) % SETTINGS_TABS.length] as SettingsTab;
    onTab(next);
    tabs.current[SETTINGS_TABS.indexOf(next)]?.focus();
  };
  const onKeyDown = (e: KeyboardEvent) => {
    const at = SETTINGS_TABS.indexOf(tab);
    const forward = vertical ? "ArrowDown" : "ArrowRight";
    const back = vertical ? "ArrowUp" : "ArrowLeft";
    const to =
      e.key === forward
        ? at + 1
        : e.key === back
          ? at - 1
          : e.key === "Home"
            ? 0
            : e.key === "End"
              ? SETTINGS_TABS.length - 1
              : null;
    if (to === null) return;
    e.preventDefault();
    go(to);
  };
  const id = (t: SettingsTab) => `settings-${t.toLowerCase().replaceAll(" ", "-")}`;
  return (
    <div className="settings-page">
      <h2 className="settings-title">Settings</h2>
      <div
        className="tabs settings-tabs"
        role="tablist"
        aria-label="Settings sections"
        aria-orientation={vertical ? "vertical" : "horizontal"}
      >
        {SETTINGS_TABS.map((t, i) => (
          <button
            key={t}
            ref={(el) => {
              tabs.current[i] = el;
            }}
            type="button"
            role="tab"
            id={`${id(t)}-tab`}
            aria-selected={t === tab}
            aria-controls={id(t)}
            tabIndex={t === tab ? 0 : -1}
            onClick={() => onTab(t)}
            onKeyDown={onKeyDown}
          >
            {t}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        className="settings-section"
        id={id(tab)}
        aria-labelledby={`${id(tab)}-tab`}
        key={tab}
      >
        {section(tab)}
      </div>
    </div>
  );
}
