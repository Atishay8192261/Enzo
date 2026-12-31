import list from "./popular.json" with { type: "json" };

/** A service whose own hosted MCP server signs people in by itself (ADR 0098). */
export interface PopularConnector {
  name: string;
  label: string;
  url: string;
  /** What Enzo reaches there, in a few words. */
  what: string;
  /** Worth knowing before signing in there. */
  tip?: string;
  /** Not offered yet: what Enzo may use there is not proven (ADR 0115). */
  hidden?: boolean;
}

/**
 * Popular services that sign in with one click (#230 D13): each runs its own hosted MCP server
 * with dynamic client registration, so Connect is the whole setup. The list is JSON so
 * `scripts/check_sign_ins.py` tries the same addresses. Slack, Asana, Canva and Figma are not
 * here: their servers take only apps registered (or approved) by hand. Hugging Face stays
 * `hidden` until one real sign-in has shown its tools' names and which only read. What Enzo may do at each is the gateway's to decide, not this list's:
 * the gateway keeps the same addresses itself (`connectors/known.py`), and a test compares them.
 */
export const EVERY_POPULAR: readonly PopularConnector[] = list;

/** The ones Enzo offers now. */
export const POPULAR = EVERY_POPULAR.filter((p) => !p.hidden);

/** The popular service with this name, however it is typed ("Notion", "notion"). */
export function popular(name: string): PopularConnector | undefined {
  const wanted = name.toLowerCase();
  return POPULAR.find((p) => p.name === wanted);
}

/** Its tip, for the server at this address (null: none), while the user signs in there. */
export function tipFor(url: string | undefined): string | null {
  return EVERY_POPULAR.find((p) => p.url === url)?.tip ?? null;
}

/** Whether a connector stopped because its sign-in ended: one click signs in again. */
export function signInEnded(c: {
  sign_in: boolean;
  state: string;
  detail: string | null;
}): boolean {
  return c.sign_in && c.state !== "working" && /sign in again/i.test(c.detail ?? "");
}
