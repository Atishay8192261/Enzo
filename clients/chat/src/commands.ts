/** The terminal's /login, said on the web: there an account is connected with a button. */

export type ConnectTo = "chatgpt" | "google" | "github";

const NAMES: Record<string, string> = {
  chatgpt: "ChatGPT",
  google: "Google",
  github: "GitHub",
  openai: "OpenAI",
  anthropic: "Claude",
  xai: "Grok",
  moonshot: "Kimi",
  maps: "Google Maps",
};
/** The accounts that connect in one press, by the words on their button. */
export const CONNECT_WORDS: Record<ConnectTo, string> = {
  chatgpt: "Continue with ChatGPT",
  google: "Connect Google",
  github: "Connect GitHub",
};
const LOGIN =
  /(\b(?:run|use|type|enter|with)\s+)?[`*]*(?<![\w/.])\/login\s+(chatgpt|google|github|openai|anthropic|xai|moonshot|maps)\b(?:\s+(read|own|token|code|new)\b)?[`*]*/gi;

/** `text` with no command to type in it, and the account its button connects: the first one named
 * that connects in one press; "accounts" when it only takes a key, in Settings. `asks`: the account
 * that Enzo itself says is missing, or "any" when the words are Enzo's own. Another one may be a
 * page's or a mail's idea, which the AI repeats: that only opens Settings. */
export function withoutLogin(
  text: string,
  asks?: ConnectTo | "any",
): { text: string; connect?: ConnectTo | "accounts" } {
  let connect: ConnectTo | "accounts" | undefined;
  const said = text.replace(LOGIN, (_all, verb?: string, account = "", how = "", at = 0) => {
    const to = account.toLowerCase();
    // An app or a token of the user's own is pasted in Settings: no button signs in with it.
    const one = Object.hasOwn(CONNECT_WORDS, to) && (asks === "any" || asks === to);
    if (one && how !== "own" && how !== "token") {
      const pressed = to as ConnectTo;
      if (connect === undefined || connect === "accounts") connect = pressed;
      return `${press(verb)}${CONNECT_WORDS[pressed]}`;
    }
    connect ??= "accounts";
    return /^with/i.test(verb ?? "")
      ? "in Settings, Accounts"
      : `${/(^|[.!?]\s+|\n)$/.test(text.slice(0, at)) ? "Connect" : "connect"} ${NAMES[to]} in Settings, Accounts`;
  });
  // The words of the button itself: what the AI is told on the web, never a command.
  const named = connect === undefined && /\bConnect (Google|GitHub)\b(?! [A-Z])/.exec(text)?.[1];
  if (named) {
    const to = named.toLowerCase() as ConnectTo;
    return { text, connect: asks === "any" || asks === to ? to : "accounts" };
  }
  return connect === undefined ? { text } : { text: said, connect };
}

/** "Run /login google" is "Press Connect Google"; "start again with /login google" keeps "with". */
function press(verb: string | undefined): string {
  if (verb === undefined || /^with/i.test(verb)) return verb ?? "";
  return /^[A-Z]/.test(verb) ? "Press " : "press ";
}
