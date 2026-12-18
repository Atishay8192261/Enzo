import type { GatewayClient, LoginMethod, LoginVault, SavedLogin } from "@enzo/sdk";

/** The login vault (ADR 0093): set up, unlock, lock, add, delete and list. */
export type LoginsClient = Pick<
  GatewayClient,
  "logins" | "loginsSetup" | "loginsUnlock" | "loginsLock" | "loginAdd" | "loginDelete"
>;

/** How each sign-in method reads, the same on every surface. */
export const LOGIN_METHODS: Record<LoginMethod, string> = {
  password: "Password",
  google: "Google",
  microsoft: "Microsoft",
  email_code: "Emailed code",
};

/** "ada on https://example.com", and how it signs in when that isn't a password. */
export function loginLine(l: SavedLogin): string {
  const how = l.method && l.method !== "password" ? ` (${LOGIN_METHODS[l.method]})` : "";
  return `${l.username} on ${l.site}${how}`;
}

/** The shortest passphrase the gateway accepts. */
export const MIN_PASSPHRASE = 12;

/** The vault in plain words, the same on every surface: its state, then each login by number. */
export function loginsWords(v: LoginVault): string {
  if (!v.set_up) {
    return "No login vault yet. /logins unlock asks for a passphrase to create one. It is never kept or sent anywhere but your Enzo.";
  }
  const state = v.unlocked
    ? "The login vault is unlocked: Enzo can sign in where you approve it."
    : "The login vault is locked. /logins unlock opens it.";
  if (v.logins.length === 0)
    return `${state}\nNo saved logins. /logins add <site> <username> saves one.`;
  const lines = v.logins.map((l, i) => `${i + 1}. ${loginLine(l)}`);
  return [state, ...lines, "/logins delete <n> forgets one."].join("\n");
}
