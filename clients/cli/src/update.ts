import type { GatewayClient, UpdateStatus } from "@enzo/sdk";

export type UpdateClient = Pick<GatewayClient, "update" | "applyUpdate" | "health">;

/** The terminal app's exit code that asks the launcher to start it again (`enzo -c`) on the
 * Enzo just installed (ADR 0054). */
export const RESTART_CODE = 75;

/** The gateway already runs a newer Enzo than this app (updated from the web app, or by
 * `enzo update`): restarting the app finishes the update. */
export function restartNeeded(found: UpdateStatus | null, version: string): boolean {
  return found !== null && version !== "dev" && newer(found.current, version);
}

/** The line across the top of the app, or null for none. `hidden`: the release (or the restart
 * onto an installed one) put off with `/update later`, until the app starts again. */
export function updateLine(
  found: UpdateStatus | null,
  version: string,
  hidden: string | null,
): string | null {
  if (found === null) return null;
  if (restartNeeded(found, version))
    return hidden === found.current
      ? null
      : `↑ Enzo ${found.current} is installed · click or /update to restart onto it`;
  if (!found.available || found.latest === null || hidden === found.latest) return null;
  const out = `↑ Enzo ${found.latest} is out (you have ${found.current})`;
  return found.can_update ? `${out} · click or /update to install` : `${out} · /update says how`;
}

/** a > b for release numbers like 0.10.2 (pre-releases never reach the apps). */
function newer(a: string, b: string): boolean {
  const x = a.split(".").map(Number);
  const y = b.split(".").map(Number);
  if ([...x, ...y].some(Number.isNaN)) return false;
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] ?? 0) - (y[i] ?? 0);
    if (d !== 0) return d > 0;
  }
  return false;
}
