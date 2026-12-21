import type { FeedItem, Home, HomeHappened, HomeSuggestion, Idea, Panel } from "@enzo/sdk";
import { fireEvent, screen, within } from "@testing-library/react";

/** `GET /home` with nothing to show: every band is empty, so none is drawn. */
export const EMPTY_HOME: Home = {
  setup: null,
  needs_you: [],
  today: null,
  happened: [],
  suggestions: [],
  panels: [],
};

/** `GET /home` with what a test names; every other band is empty. */
export const homeOf = (some: Partial<Home> = {}): Home => ({ ...EMPTY_HOME, ...some });

/** Tests run in a narrow window (jsdom has no matchMedia): the capsule holds Home, Chat and
 * Projects, and the avatar opens Settings. These walk the app the way a user does. */

/** The Home tab: its bands of cards (ADR 0101). */
export async function openHome(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name: /^Home/ }));
  return screen.findByRole("region", { name: "Home" });
}

/** The Projects tab: every chat but the main one. */
export async function openProjects(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name: "Projects" }));
  return screen.findByRole("region", { name: "Projects" });
}

/** The Chat tab: from anywhere else it opens the main chat. */
export async function openChatTab(): Promise<void> {
  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));
}

/** The main chat, reached the way the user reaches it from a project: Projects, then Chat. */
export async function openMain(): Promise<void> {
  await openProjects();
  await openChatTab();
}

/** Settings from the avatar, on a section's page when one is named. */
export async function openSettings(section?: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name: /^Settings/ }));
  const page = await screen.findByRole("dialog", { name: "Settings" });
  if (section) fireEvent.click(await within(page).findByRole("button", { name: section }));
  return page;
}

/** The `•••` menu at the top right of the chat: the model, the context meter, Back, Fork and Export. */
export async function openMenu(): Promise<HTMLElement> {
  const more = await screen.findByRole("button", { name: "More" });
  if (more.getAttribute("aria-expanded") !== "true") fireEvent.click(more);
  return screen.findByRole("group", { name: "Chat menu" });
}

/** `+` in Projects: a new chat (or the open blank one, kept). */
export async function newChat(): Promise<void> {
  const projects = await openProjects();
  fireEvent.click(within(projects).getByRole("button", { name: "New chat" }));
}

/** "Temporary chat" at the bottom of Projects. */
export async function startTemporary(): Promise<void> {
  const projects = await openProjects();
  fireEvent.click(within(projects).getByRole("button", { name: "Temporary chat" }));
}

/** A card of Home: opens the Home tab, then finds the card by its name. */
export async function homeCard(name: string): Promise<HTMLElement> {
  await openHome();
  return screen.findByRole("region", { name });
}

/** A project's row in the list, to open it. */
export async function projectRow(name: string): Promise<HTMLElement> {
  const projects = await openProjects();
  return within(projects).findByRole("button", { name });
}

const BACK = "Back to the previous chat";

/** Back, in the `•••` menu. */
export async function backButton(): Promise<HTMLElement> {
  return within(await openMenu()).findByRole("button", { name: BACK });
}

/** Back, or null when the menu has none. */
export async function queryBack(): Promise<HTMLElement | null> {
  return within(await openMenu()).queryByRole("button", { name: BACK });
}

/** A panel as `GET /home` sends it: built-in by default, `on`, filled. */
export const panelOf = (key: string, title: string, some: Partial<Panel> = {}): Panel => ({
  key,
  builtin: true,
  title,
  icon: key,
  blocks: [],
  refreshed_at: null,
  state: "on",
  reason: null,
  every: null,
  chat_id: null,
  refreshing: false,
  hidden: false,
  ...some,
});

/** Home with the Ideas panel, and Enzo's suggestions above it. */
export const ideasHome = (suggestions: Idea[] = []): Home =>
  homeOf({
    panels: [panelOf("ideas", "Ideas")],
    suggestions: suggestions.map((i) => suggestionOf(i)),
  });

/** An idea as Home sends it: a plain one, with no pattern. */
export const suggestionOf = (idea: Idea, some: Partial<HomeSuggestion> = {}): HomeSuggestion => ({
  ...idea,
  kind: "idea",
  ask: null,
  routine: null,
  parts: [],
  schedule_text: null,
  ...some,
});

/** A feed item as Home's Happened band holds it. */
export const happened = (item: FeedItem, n = 0): HomeHappened => ({
  ...item,
  key: `${item.kind}:${item.conversation_id}:${n}`,
  running: false,
});
