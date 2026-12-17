import type { GatewayClient, LoginVault } from "@enzo/sdk";

/** The login vault (ADR 0093): set up, unlock, lock, add, delete and list. */
export type LoginsClient = Pick<
  GatewayClient,
  "logins" | "loginsSetup" | "loginsUnlock" | "loginsLock" | "loginAdd" | "loginDelete"
>;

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
  const lines = v.logins.map((l, i) => `${i + 1}. ${l.username} on ${l.site}`);
  return [state, ...lines, "/logins delete <n> forgets one."].join("\n");
}
