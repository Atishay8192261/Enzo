import list from "./popular.json" with { type: "json" };

/** A service whose own hosted MCP server signs people in by itself (ADR 0098). */
export interface PopularConnector {
  name: string;
  label: string;
  url: string;
  /** What Enzo reaches there, in a few words. */
  what: string;
}

/**
 * Popular services that sign in with one click (#230 D13): each runs its own hosted MCP server
 * with dynamic client registration, so Connect is the whole setup. The list is JSON so
 * `scripts/check_sign_ins.py` tries the same addresses. Slack, Asana, Canva and Figma are not
 * here: their servers take only apps registered (or approved) by hand.
 */
export const POPULAR: readonly PopularConnector[] = list;

/** The popular service with this name, however it is typed ("Notion", "notion"). */
export function popular(name: string): PopularConnector | undefined {
  const wanted = name.toLowerCase();
  return POPULAR.find((p) => p.name === wanted);
}
