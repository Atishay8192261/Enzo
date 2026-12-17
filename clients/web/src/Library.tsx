import { KIND_WORDS, type LibraryClient, libraryFacts, libraryOrigin } from "@enzo/chat";
import type { LibraryItem, LibraryKind, LibraryText } from "@enzo/sdk";
import { useEffect, useState } from "react";
import { saveFile } from "./Files.tsx";
import { Markdown } from "./Markdown.tsx";

const KINDS: (LibraryKind | "")[] = ["", "document", "sheet", "web_page", "deck", "other"];

/**
 * The Library (spec §10.2, ADR 0042): the documents, sheets, decks and web pages the user keeps.
 * Search by words (titles, places and what they say) and by meaning (ADR 0047), open one to
 * read it here, save a copy,
 * or move it to the trash (it stays recoverable in the Enzo folder).
 */
export function Library({ client }: { client: LibraryClient }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<LibraryKind | "">("");
  const [items, setItems] = useState<LibraryItem[] | null>(null);
  const [folder, setFolder] = useState("");
  const [byMeaning, setByMeaning] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<LibraryItem | null>(null);
  const [removing, setRemoving] = useState<number | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: reload asks again on purpose
  useEffect(() => {
    let live = true;
    const wait = setTimeout(() => {
      client
        .library(query, kind || undefined)
        .then((list) => {
          if (!live) return;
          setItems(list.items);
          setFolder(list.folder);
          setByMeaning(list.by_meaning);
          setError(null);
        })
        .catch((e: unknown) => live && setError(`Couldn't load your Library: ${message(e)}`));
    }, 200);
    return () => {
      live = false;
      clearTimeout(wait);
    };
  }, [client, query, kind, reload]);

  const save = async (item: LibraryItem) => {
    try {
      await saveFile(client, item.path, item.location.split("/").pop() ?? item.title);
    } catch (e: unknown) {
      setError(`Couldn't save ${item.title}: ${message(e)}`);
    }
  };

  const remove = async (item: LibraryItem) => {
    setRemoving(null);
    try {
      await client.removeFromLibrary(item.id);
      setSaid(
        `Moved “${item.title}” to the trash. It can still be recovered from ${folder}/.enzo/trash.`,
      );
      setOpen(null);
      setReload((n) => n + 1);
    } catch (e: unknown) {
      setError(`Couldn't remove ${item.title}: ${message(e)}`);
    }
  };

  if (open) {
    return (
      <Reader
        item={open}
        client={client}
        onBack={() => setOpen(null)}
        onSave={() => void save(open)}
      />
    );
  }

  return (
    <div className="library">
      <h2>Library</h2>
      <p className="muted">
        What Enzo made for you and what you kept, in {folder || "your Enzo folder"}.
      </p>
      <div className="library-search">
        <input
          type="search"
          className="library-query"
          aria-label="Search your Library"
          placeholder="Search titles and contents"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value as LibraryKind | "")}
        >
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {k ? `${KIND_WORDS[k]}s` : "All kinds"}
            </option>
          ))}
        </select>
      </div>
      {query && !byMeaning && (
        <p className="muted">
          Searched by words only: search by meaning is off on this computer or still getting ready.
        </p>
      )}
      {said && <p role="status">{said}</p>}
      {error && <p role="alert">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && (
        <p className="muted">
          {query || kind
            ? "Nothing matches."
            : "Nothing yet. Files Enzo makes for you land here, like a plan, a sheet or a page."}
        </p>
      )}
      <ul className="library-items">
        {items?.map((item) => (
          <li key={item.id} className="library-item">
            <button type="button" className="library-title" onClick={() => setOpen(item)}>
              {item.title}
            </button>
            <small>
              {libraryFacts(item)} · {libraryOrigin(item)}
            </small>
            <small className="where">{item.location}</small>
            {removing === item.id ? (
              <fieldset className="buttons confirm" aria-label={`Remove ${item.title}?`}>
                <span>Move it to the trash?</span>
                <button type="button" className="danger" onClick={() => void remove(item)}>
                  Move to trash
                </button>
                <button type="button" onClick={() => setRemoving(null)}>
                  Keep
                </button>
              </fieldset>
            ) : (
              <div className="buttons">
                <button type="button" onClick={() => setOpen(item)}>
                  Open
                </button>
                <button type="button" onClick={() => void save(item)}>
                  Save
                </button>
                <button type="button" className="ghost" onClick={() => setRemoving(item.id)}>
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * One item, read here: a web page drawn in a sandbox where nothing runs, a sheet as a table,
 * Markdown as a reply is, anything else (PDF, Word) as its text.
 */
export function Reader({
  item,
  client,
  onBack,
  onSave,
}: {
  item: LibraryItem;
  client: Pick<LibraryClient, "file" | "libraryText">;
  onBack: () => void;
  onSave: () => void;
}) {
  const [text, setText] = useState<LibraryText | null>(null);
  const [page, setPage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const load =
      item.kind === "web_page"
        ? client
            .file(item.path)
            .then((blob) => blob.text())
            .then((html) => live && setPage(html))
        : client.libraryText(item.id).then((t) => live && setText(t));
    load.catch((e: unknown) => live && setError(`Couldn't open ${item.title}: ${message(e)}`));
    return () => {
      live = false;
    };
  }, [client, item]);
  const name = item.path.toLowerCase();
  return (
    <div className="library reader">
      <div className="reader-head">
        <button type="button" className="ghost" onClick={onBack}>
          ← Library
        </button>
        <button type="button" onClick={onSave}>
          Save
        </button>
      </div>
      <h2>{item.title}</h2>
      <small className="muted">
        {libraryFacts(item)} · {libraryOrigin(item)}
      </small>
      {error && <p role="alert">{error}</p>}
      {page !== null && (
        // sandbox="" : no scripts, no forms, no same-origin access to Enzo. CSP inside too.
        <iframe className="reader-page" title={item.title} sandbox="" srcDoc={page} />
      )}
      {text &&
        (name.endsWith(".csv") || name.endsWith(".tsv") ? (
          <SheetTable text={text.text} tab={name.endsWith(".tsv")} />
        ) : name.endsWith(".md") || name.endsWith(".markdown") ? (
          <Markdown text={text.text} />
        ) : (
          <pre className="reader-text">{text.text}</pre>
        ))}
      {text?.truncated && <p className="muted">This is the start of it. Save it to read it all.</p>}
    </div>
  );
}

/** A sheet as a table (the first row is its header). */
export function SheetTable({ text, tab = false }: { text: string; tab?: boolean }) {
  const rows = parseCsv(text, tab ? "\t" : ",").slice(0, 500);
  const [head, ...body] = rows;
  return (
    <div className="md-table">
      <table>
        <thead>
          <tr>
            {head?.map((c, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: columns are positional
              <th key={i}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, r) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows are positional
            <tr key={r}>
              {row.map((c, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: columns are positional
                <td key={i}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** RFC 4180 CSV: quoted fields with doubled quotes, commas and new lines inside quotes. */
export function parseCsv(text: string, sep = ","): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"' && cell === "") quoted = true;
    else if (c === sep) {
      row.push(cell);
      cell = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  if (cell !== "" || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

function message(e: unknown): string {
  return e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : String(e);
}
