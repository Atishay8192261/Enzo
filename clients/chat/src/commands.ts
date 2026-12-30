/** The terminal's /login, said on the web: there an account is connected with a button. */

export type ConnectTo = "chatgpt" | "google" | "github";

const NAMES: Record<string, string> = {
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
  /(\b(?:run|use|type|enter|with)\s+)?[`*]*(?<![\w/.])\/login (chatgpt|google|github|openai|anthropic|xai|moonshot|maps)\b(?: (read|own|token|code|new)\b)?[`*]*/gi;

/** `text` with no command to type in it, and the account its button connects: the first one named
 * that connects in one press; "accounts" when it only takes a key, in Settings. */
export function withoutLogin(text: string): { text: string; connect?: ConnectTo | "accounts" } {
  let connect: ConnectTo | "accounts" | undefined;
  const said = text.replace(LOGIN, (_all, verb?: string, account = "", how = "") => {
    const to = account.toLowerCase();
    // An app or a token of the user's own is pasted in Settings: no button signs in with it.
    if (Object.hasOwn(CONNECT_WORDS, to) && how !== "own" && how !== "token") {
      const pressed = to as ConnectTo;
      if (connect === undefined || connect === "accounts") connect = pressed;
      return `${press(verb)}${CONNECT_WORDS[pressed]}`;
    }
    connect ??= "accounts";
    return /^with/i.test(verb ?? "")
      ? "in Settings, Accounts"
      : `connect ${NAMES[to]} in Settings, Accounts`;
  });
  return connect === undefined ? { text } : { text: said, connect };
}

/** "Run /login google" is "Press Connect Google"; "start again with /login google" keeps "with". */
function press(verb: string | undefined): string {
  if (verb === undefined || /^with/i.test(verb)) return verb ?? "";
  return /^[A-Z]/.test(verb) ? "Press " : "press ";
}
