/**
 * The Library in the terminal (spec §10.2, ADR 0042): `/library [words]` lists what the user
 * keeps; Enter on one offers Open (a copy, in the computer's own app), Save a copy (to
 * Downloads) and Remove (to the trash, after a yes). Copies come through the gateway, so they
 * work when Enzo runs on another machine (`enzo deploy`).
 */
import { existsSync, lstatSync } from "node:fs";
import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { basename, extname, join } from "node:path";
import { type LibraryClient, libraryFacts, libraryOrigin } from "@enzo/chat";
import type { LibraryItem } from "@enzo/sdk";
import type { Choice } from "./Picker.tsx";

/** Where "Save a copy" puts files: ~/Downloads, or home when there is none. */
export function downloadsDir(): string {
  const downloads = join(homedir(), "Downloads");
  return existsSync(downloads) ? downloads : homedir();
}

/** The items as picker choices: Enter shows what can be done with one. */
export function libraryChoices(items: LibraryItem[]): Choice[] {
  return items.map((item) => ({
    label: item.title,
    description: `${libraryFacts(item)} · ${libraryOrigin(item)}`,
    value: `/libitem ${item.id}`,
  }));
}

/** What can be done with one item. */
export function itemChoices(item: LibraryItem): Choice[] {
  return [
    { label: "Open", description: "in this computer's app for it", value: `/libopen ${item.id}` },
    { label: "Save a copy", description: "to your Downloads", value: `/libsave ${item.id}` },
    { label: "Remove", description: "to the trash, asks first", value: `/libremove ${item.id}` },
  ];
}

/** A free name in ``folder``: ``name``, else ``name (2).ext`` and so on. */
/** Anything at ``path``, a link that leads nowhere included (``existsSync`` follows links). */
function taken(path: string): boolean {
  try {
    lstatSync(path);
    return true;
  } catch {
    return false;
  }
}

export function freePath(folder: string, name: string, exists = taken): string {
  const ext = extname(name);
  const stem = basename(name, ext);
  let path = join(folder, name);
  for (let n = 2; exists(path); n++) path = join(folder, `${stem} (${n})${ext}`);
  return path;
}

/** Saves a copy of the item's file in ``folder`` and says where. */
export async function saveCopy(
  client: Pick<LibraryClient, "file">,
  item: LibraryItem,
  folder: string,
): Promise<string> {
  const blob = await client.file(item.path);
  await mkdir(folder, { recursive: true });
  const target = freePath(folder, basename(item.path));
  // "wx": never through a file or link that appeared after freePath looked.
  await writeFile(target, new Uint8Array(await blob.arrayBuffer()), { flag: "wx" });
  return target;
}

/** Opens a fresh copy of the item in the computer's own app (``open`` / ``xdg-open``). */
export async function openCopy(
  client: Pick<LibraryClient, "file">,
  item: LibraryItem,
  open: (path: string) => Promise<void>,
): Promise<string> {
  // A new folder only this user can open, with a name nobody can guess: the shared temp folder
  // lets any user make /tmp/enzo-library/<id> first and swap the copy (security review M21).
  const folder = await mkdtemp(join(tmpdir(), `enzo-library-${item.id}-`));
  const path = await saveCopy(client, item, folder);
  await open(path);
  return path;
}
