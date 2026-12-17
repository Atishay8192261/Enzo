import { type FilesClient, fileSize } from "@enzo/chat";
import { type DeliveredFile, GatewayError } from "@enzo/sdk";
import { useEffect, useState } from "react";
import { Lightbox } from "./Thread.tsx";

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
  // Files found gone when saved: deleted later in the chat or by the user (a reopened chat no
  // longer lists them). Each stays, marked, so a save after an undo works; marked per delivery,
  // so a reply that makes the file again shows it as new.
  const [gone, setGone] = useState<ReadonlySet<DeliveredFile>>(new Set());
  const mark = (file: DeliveredFile, isGone: boolean) =>
    setGone((g) => {
      if (g.has(file) === isGone) return g;
      const next = new Set(g);
      if (isGone) next.add(file);
      else next.delete(file);
      return next;
    });

  const save = async (file: DeliveredFile) => {
    setFailed(null);
    try {
      await saveFile(client, file.path, file.name);
      mark(file, false);
    } catch (e: unknown) {
      if (e instanceof GatewayError && e.status === 404) {
        mark(file, true);
        setFailed(`${file.name} is no longer in your Enzo folder: it was moved or deleted.`);
        return;
      }
      const why = e instanceof Error ? e.message : String(e);
      setFailed(`Couldn't save ${file.name}: ${why}`);
    }
  };

  return (
    <>
      <ul className="files" aria-label="Files">
        {files.map((f) => (
          <li key={f.path}>
            {shows(f.media_type) && (
              <Preview file={f} client={client} onSave={() => void save(f)} />
            )}
            <button
              type="button"
              className={gone.has(f) ? "file gone" : "file"}
              onClick={() => void save(f)}
              aria-label={`Save ${f.name}`}
              title={f.location}
            >
              <span className="file-icon" aria-hidden="true">
                ⤓
              </span>
              <span className="file-name">{f.name}</span>
              <small>
                {gone.has(f)
                  ? "No longer in your Enzo folder"
                  : `${fileSize(f.bytes)} · ${f.location}`}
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

/** Pictures and videos Enzo made are shown in the chat, not only offered to save (ADR 0045). */
const SHOWN = new Set([
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
  "video/mp4",
  "video/webm",
]);

export function shows(mediaType: string): boolean {
  return SHOWN.has(mediaType);
}

/** The file, fetched through the gateway with the token, shown from a local blob link. */
function Preview({
  file,
  client,
  onSave,
}: {
  file: DeliveredFile;
  client: FilesClient;
  onSave: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [large, setLarge] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let made: string | null = null;
    let live = true;
    client
      .file(file.path)
      .then((blob) => {
        if (!live) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [client, file.path]);
  if (failed) return null; // the save button below still says what went wrong
  if (!url)
    return <div className="preview loading" role="status" aria-label={`Loading ${file.name}`} />;
  if (file.media_type.startsWith("video/")) {
    // biome-ignore lint/a11y/useMediaCaption: a video Enzo made has no captions to offer
    return <video className="preview" src={url} controls aria-label={file.name} />;
  }
  return (
    <>
      <button
        type="button"
        className="thumb"
        aria-label={`Open ${file.name}`}
        onClick={(e) => {
          e.currentTarget.focus(); // the lightbox gives it back on close
          setLarge(true);
        }}
      >
        <img className="preview" src={url} alt={file.name} />
      </button>
      {large && (
        <Lightbox name={file.name} src={url} onDownload={onSave} onClose={() => setLarge(false)} />
      )}
    </>
  );
}
