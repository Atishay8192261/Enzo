import type { ReactNode } from "react";
import { Icon, type IconName } from "./Shell.tsx";

/** The rows of Settings, in groups, in the order the first page shows them. */
export const SETTINGS_GROUPS = [
  ["Accounts", "Connections", "Phone"],
  ["Enzo", "About you", "Memories"],
  ["Quiet hours", "Spending", "Images and videos"],
  ["Code projects", "Playbooks"],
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
  "Quiet hours": "moon",
  Spending: "coin",
  "Images and videos": "image",
  "Code projects": "code",
  Playbooks: "list",
  Appearance: "sun",
  "About Enzo": "info",
};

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
}: {
  section: SettingsSection | null;
  onSection: (section: SettingsSection | null) => void;
  /** Enzo's version, when the gateway told it. */
  version: string | null;
  /** The "New version" card, when an update is out. */
  update: ReactNode;
  /** The parts of one section, each shown in its own glass group. */
  content: (section: SettingsSection) => ReactNode[];
}) {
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
    <div className="settings-page">
      <header className="settings-head first">
        <div>
          <h2 className="settings-title">Settings</h2>
          {version && <p className="caption">Enzo {version}</p>}
        </div>
      </header>
      {update}
      {SETTINGS_GROUPS.map((group) => (
        <ul className="group rows" key={group[0]}>
          {group.map((name) => (
            <li key={name}>
              <button type="button" className="row" onClick={() => onSection(name)}>
                <Icon name={ICONS[name]} />
                <span>{name}</span>
                <Icon name="forward" />
              </button>
            </li>
          ))}
        </ul>
      ))}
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
