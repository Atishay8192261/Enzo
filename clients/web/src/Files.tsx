import { type FilesClient, fileSize } from "@enzo/chat";
import type { DeliveredFile } from "@enzo/sdk";
import { useState } from "react";

/** Save a file from the Enzo folder through the gateway (with the token), as a download. */
export async function saveFile(client: FilesClient, path: string, name: string): Promise<void> {
  const blob = await client.file(path);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/**
 * The files a reply made, under it, each ready to save (spec §3 step 7, §10.3; ADR 0038).
 * The download goes through the gateway with the token, so it works the same when Enzo runs
 * on another machine (`enzo deploy`).
 */
export function Files({ files, client }: { files: DeliveredFile[]; client: FilesClient }) {
  const [failed, setFailed] = useState<string | null>(null);

  const save = async (file: DeliveredFile) => {
    setFailed(null);
    try {
      await saveFile(client, file.path, file.name);
    } catch (e: unknown) {
      const why = e instanceof Error ? e.message : String(e);
      setFailed(`Couldn't save ${file.name}: ${why}`);
    }
  };

  return (
    <>
      <ul className="files" aria-label="Files">
        {files.map((f) => (
          <li key={f.path}>
            <button
              type="button"
              className="file"
              onClick={() => void save(f)}
              aria-label={`Save ${f.name}`}
              title={f.location}
            >
              <span className="file-icon" aria-hidden="true">
                ⤓
              </span>
              <span className="file-name">{f.name}</span>
              <small>
                {fileSize(f.bytes)} · {f.location}
              </small>
            </button>
          </li>
        ))}
      </ul>
      {failed && (
        <p className="file-error" role="alert">
          {failed}
        </p>
      )}
    </>
  );
}
