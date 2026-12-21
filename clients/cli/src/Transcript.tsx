import {
  type ChatItem,
  cardLines,
  DEFAULT_NAME,
  describeStats,
  fallbackWords,
  fileSize,
  formatClock,
  formatDuration,
  placeCitations,
  STEP_MARK,
  sourcesByService,
  stepNote,
  USED_HINT,
  uncheckedWords,
  usedLines,
  usedNumbered,
  usedWords,
  userText,
} from "@enzo/chat";
import type { DeliveredFile, Card as ReplyCard, Source, Used } from "@enzo/sdk";
import type { SyntaxStyle } from "@opentui/core";
import { useTerminalDimensions } from "@opentui/react";
import { useContext, useEffect, useState } from "react";
import type { Reply } from "./commands.ts";
import { linksOutOfTables, urlsOnTheirOwnLines } from "./links.ts";
import {
  drawable,
  type ImageProtocol,
  ImagesContext,
  imageRows,
  imageSized,
  placeholder,
} from "./terminalImages.ts";
import { COLOR, fg } from "./theme.ts";

/** A command's output, kept in the chat under the command that made it (#36). */
export interface Card {
  id: number;
  /** Shown after this many chat items. */
  at: number;
  /** The command as typed, e.g. "/models". */
  command: string;
  reply: Exclude<Reply, null>;
}

const FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";

/** Only blocks with an address in them go through the link hook. */
const URL_SCHEMES = ["http://", "https://"] as const;

export function Spinner({ color = COLOR.accent }: { color?: string }) {
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setFrame((f) => (f + 1) % FRAMES.length), 80);
    return () => clearInterval(timer);
  }, []);
  return <span fg={color}>{FRAMES[frame]}</span>;
}

/** Enzo's side of a turn starts with its name; what follows hangs under it. */
/** The lead above each reply: Enzo, or the name the user gave it (ADR 0081). */
export function EnzoHeader({ name = DEFAULT_NAME }: { name?: string }) {
  return (
    <box marginTop={1} flexShrink={0}>
      <text>
        <span fg={COLOR.accent}>◆ </span>
        <strong>{name.toLowerCase()}</strong>
      </text>
    </box>
  );
}

export function Item({
  item,
  markdown,
  details,
}: {
  item: ChatItem;
  markdown: SyntaxStyle;
  /** Show the facts behind each message: times, tokens, cost (#49). */
  details: boolean;
}) {
  switch (item.role) {
    case "user":
      return <UserMessage item={item} details={details} />;
    case "assistant":
      return <ReplyBlock item={item} markdown={markdown} details={details} />;
    case "step":
      return <Step item={item} details={details} />;
    case "notice":
      return <Notice item={item} details={details} />;
  }
}

/** The user's message as a card, with when it was sent. */
function UserMessage({ item, details }: { item: ChatItem; details: boolean }) {
  const when = details && item.at ? ` · ${formatClock(item.at)}` : "";
  return (
    <box
      border
      borderStyle="rounded"
      borderColor={item.unsent ? COLOR.error : COLOR.faint}
      title={item.unsent ? " you · not sent " : ` you${when} `}
      titleAlignment="left"
      paddingLeft={1}
      paddingRight={1}
      marginTop={1}
      flexShrink={0}
    >
      <text>{userText(item)}</text>
      {item.images?.length ? <AttachedImages ids={item.images} /> : null}
    </box>
  );
}

/** The images a user message carries: one attached here is drawn from its file or bytes, else a
 * line names the file; one from an older chat or another app is fetched from the gateway and
 * drawn where the terminal can (the words already say "[image]" when it cannot). */
function AttachedImages({ ids }: { ids: string[] }) {
  const { protocol, known } = useContext(ImagesContext);
  return (
    <>
      {ids.map((id) => {
        const image = known.get(id);
        if (!image) return protocol === "off" ? null : <KeptImage key={id} id={id} />;
        const source = image.bytes ?? image.path;
        if (protocol !== "off" && source) {
          return <InlineImage key={id} source={source} protocol={protocol} label={image.path} />;
        }
        return image.path ? (
          <text key={id} fg={COLOR.dim}>
            {placeholder(image.path)}
          </text>
        ) : null;
      })}
    </>
  );
}

/** An image the renderer draws in the transcript's own grid, as wide as fits and no taller than
 * a screen's half. A file that cannot be read or decoded falls back to its placeholder. */
function InlineImage({
  source,
  protocol,
  label,
}: {
  source: string | Uint8Array;
  protocol: Exclude<ImageProtocol, "off">;
  label: string | undefined;
}) {
  const { width, height } = useTerminalDimensions();
  const [rows, setRows] = useState(1);
  const [failed, setFailed] = useState(false);
  if (failed) return <text fg={COLOR.dim}>{placeholder(label)}</text>;
  const columns = Math.max(4, Math.min(60, width - 10));
  const cap = Math.max(1, Math.min(20, Math.floor(height / 2)));
  return (
    <box width={columns} height={rows} flexShrink={0}>
      <image
        source={source}
        protocol={protocol}
        fit="fit"
        width={columns}
        height={rows}
        onLoad={(img) => setRows(imageRows(columns, img.width, img.height, cap))}
        onError={() => setFailed(true)}
      />
    </box>
  );
}

/** An image kept by the gateway before this run, fetched by its id; nothing when it can't be. */
function KeptImage({ id }: { id: string }) {
  const { protocol, kept } = useContext(ImagesContext);
  const [bytes, setBytes] = useState<Uint8Array | null>(null);
  useEffect(() => {
    let live = true;
    kept(id).then(
      (b) => live && setBytes(b),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [kept, id]);
  if (protocol === "off" || !bytes) return null;
  return <InlineImage source={bytes} protocol={protocol} label={undefined} />;
}

/** An image Enzo made, fetched from the Enzo folder when the terminal can draw it. */
function MadeImage({ file }: { file: DeliveredFile }) {
  const { protocol, load } = useContext(ImagesContext);
  const [bytes, setBytes] = useState<Uint8Array | null>(null);
  useEffect(() => {
    let live = true;
    load(file.path).then(
      (b) => live && setBytes(b),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [load, file.path]);
  if (protocol === "off" || !bytes) return null;
  return <InlineImage source={bytes} protocol={protocol} label={file.location} />;
}

/** Enzo's words as formatted Markdown, then the facts behind them on one dim line (#36, #49). */
export function ReplyBlock({
  item,
  markdown,
  details,
  streaming = false,
}: {
  item: ChatItem;
  markdown: SyntaxStyle;
  details: boolean;
  streaming?: boolean;
}) {
  // Who answered is always shown, on its own line (#36); the rest only with details on.
  const model = item.stats?.usage.models.at(-1) ?? item.by;
  const facts = details ? describeStats(item) : [];
  const shown = facts.length > 0 ? facts : model ? [model] : [];
  const fallback = fallbackWords(item.stats?.usage);
  return (
    <box paddingLeft={2} flexShrink={0} flexDirection="column">
      <markdown
        content={linksOutOfTables(placeCitations(item.text))}
        syntaxStyle={markdown}
        conceal
        streaming={streaming}
        inlineHook={urlsOnTheirOwnLines}
        inlineHookFilter={URL_SCHEMES}
      />
      {item.sources?.length ? <SourceLines sources={item.sources} /> : null}
      {item.used ? <UsedLines used={item.used} listed={details} /> : null}
      {item.cards?.length ? <CardBlocks cards={item.cards} /> : null}
      {item.unchecked?.length ? (
        <text fg={COLOR.warn}>{`! ${uncheckedWords(item.unchecked)}`}</text>
      ) : null}
      {item.files?.length ? <FileLines files={item.files} /> : null}
      {shown.length > 0 ? <Facts parts={shown} /> : null}
      {fallback ? <text fg={COLOR.faint}>{`└ ${fallback}`}</text> : null}
    </box>
  );
}

/**
 * Cards a reply showed (spec §10.3, ADR 0042), as clean blocks: a title, then each item, its
 * details dim, and its source's site on a line of its own (a terminal can click or copy it).
 */
export function CardBlocks({ cards }: { cards: ReplyCard[] }) {
  return (
    <box flexDirection="column" flexShrink={0}>
      {cards.map((card, n) => (
        <box
          // biome-ignore lint/suspicious/noArrayIndexKey: a reply's cards never change order
          key={n}
          flexDirection="column"
          flexShrink={0}
          marginTop={1}
          border={["left"]}
          borderColor={COLOR.accentDim}
          paddingLeft={1}
        >
          {cardLines(card).map((line, i) => (
            <text
              // biome-ignore lint/suspicious/noArrayIndexKey: a card's lines never change
              key={i}
              {...(line.tone === "title"
                ? { fg: COLOR.accent }
                : line.tone === "link"
                  ? { fg: COLOR.link }
                  : line.tone === "detail"
                    ? { fg: COLOR.dim }
                    : {})}
            >
              {line.tone === "title" ? <strong>{line.text}</strong> : line.text}
            </text>
          ))}
        </box>
      ))}
    </box>
  );
}

/**
 * The files a reply made (spec §3 step 7, ADR 0038): each name and size, then where it is on
 * its own line, so a long path wraps whole and can be copied or clicked.
 */
/**
 * Where results Enzo never keeps came from, right under the reply (ADR 0080): the service as
 * written ("Google Maps"), then each title with its link on a line of its own (so it is never
 * wrapped mid-address).
 */
function SourceLines({ sources }: { sources: Source[] }) {
  return (
    <box flexDirection="column" flexShrink={0}>
      {sourcesByService(sources).map(([service, list]) => (
        <box key={service} flexDirection="column" flexShrink={0}>
          <text fg={COLOR.dim}>{`Sources: ${service}`}</text>
          {list.map((s) => (
            <box key={s.url} flexDirection="column" flexShrink={0}>
              <text>{`  ${s.title}`}</text>
              <text fg={COLOR.dim} wrapMode="none">{`  ${s.url}`}</text>
            </box>
          ))}
        </box>
      ))}
    </box>
  );
}

/** What Enzo used (ADR 0084): the line always; with details on, each memory and past chat. */
function UsedLines({ used, listed }: { used: Used; listed: boolean }) {
  return (
    <box flexDirection="column" flexShrink={0}>
      <text fg={COLOR.dim}>{usedWords(used)}</text>
      {listed ? (
        <text fg={COLOR.dim}>
          {[
            ...usedLines(used, true).map((line) => `  ${line}`),
            ...(usedNumbered(used) ? [`  ${USED_HINT}`] : []),
          ].join("\n")}
        </text>
      ) : null}
    </box>
  );
}

function FileLines({ files }: { files: DeliveredFile[] }) {
  const { protocol } = useContext(ImagesContext);
  return (
    <box flexDirection="column" flexShrink={0} marginTop={1}>
      {files.map((f) => (
        <box key={f.path} flexDirection="column" flexShrink={0}>
          <text>
            <span fg={COLOR.accent}>▤ </span>
            <strong>{f.name}</strong>
            <span fg={COLOR.dim}> · {fileSize(f.bytes)}</span>
          </text>
          <text fg={COLOR.dim}>{`  ${f.location}`}</text>
          {protocol !== "off" && drawable(f.media_type) && imageSized(f.bytes) ? (
            <MadeImage file={f} />
          ) : null}
        </box>
      ))}
    </box>
  );
}

/** Facts in one dim line, each part kept whole: a narrow terminal wraps between parts. */
function Facts({ parts }: { parts: string[] }) {
  return (
    <box flexDirection="row" flexWrap="wrap" flexShrink={0}>
      {parts.map((part, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: parts of a fixed line
        <text key={i} fg={COLOR.faint} wrapMode="none">
          {i === 0 ? `└ ${part}` : ` · ${part}`}
        </text>
      ))}
    </box>
  );
}

const STEP_COLOR = {
  running: COLOR.accent,
  ok: COLOR.ok,
  failed: COLOR.error,
  skipped: COLOR.dim,
  stopped: COLOR.warn,
} as const;

/**
 * One thing Enzo did, in plain words (#40), on a thin timeline: a spinner while it runs,
 * then how it went and how long it took (#49).
 */
function Step({ item, details }: { item: ChatItem; details: boolean }) {
  const status = item.status ?? "ok";
  const running = status === "running";
  const took = details && item.ms !== undefined && !running ? `  ${formatDuration(item.ms)}` : "";
  const after = running ? "" : `${stepNote(item)}${took}`;
  // How it went and how long it took are one text beside the words: a long step wraps its
  // words, never the time or "failed" alone onto a line of their own (#56).
  return (
    <box paddingLeft={2} flexShrink={0} flexDirection="row">
      <text flexShrink={1} {...fg(running ? undefined : COLOR.dim)}>
        <span fg={COLOR.faint}>│ </span>
        {running ? <Spinner /> : <span fg={STEP_COLOR[status]}>{STEP_MARK[status]}</span>}{" "}
        {running ? `${item.text}…` : item.text}
      </text>
      {after ? (
        <text flexShrink={0} wrapMode="none">
          <span fg={COLOR.dim}>{stepNote(item)}</span>
          <span fg={COLOR.faint}>{took}</span>
        </text>
      ) : null}
    </box>
  );
}

function Notice({ item, details }: { item: ChatItem; details: boolean }) {
  const facts = details ? describeStats(item) : [];
  return (
    <box paddingLeft={2} marginTop={1} flexShrink={0} flexDirection="column">
      {/* A reminder the user set stands out; other notices stay quiet. */}
      <text fg={item.reminder ? COLOR.accent : COLOR.dim}>
        {item.text}
        {item.offer === "stop" ? <span fg={COLOR.warn}> Esc stops it.</span> : null}
        {item.offer === "resend" ? (
          <span fg={COLOR.warn}> /retry sends your message again.</span>
        ) : null}
      </text>
      {item.files?.length ? <FileLines files={item.files} /> : null}
      {facts.length > 0 ? <Facts parts={facts} /> : null}
    </box>
  );
}

/** Enzo is thinking: nothing streamed yet and no step running. */
export function Thinking() {
  return (
    <box paddingLeft={2} flexShrink={0}>
      <text fg={COLOR.dim}>
        <span fg={COLOR.faint}>│ </span>
        <Spinner /> Thinking…
      </text>
    </box>
  );
}

/** A command and what it showed, as one card: never loose text that reads like a reply (#36). */
export function CommandCard({ card }: { card: Card }) {
  const { reply } = card;
  const error = typeof reply === "object" && "error" in reply;
  return (
    <box
      border
      borderStyle="rounded"
      borderColor={error ? COLOR.error : COLOR.accentDim}
      title={` ${card.command} `}
      titleAlignment="left"
      paddingLeft={1}
      paddingRight={1}
      marginTop={1}
      flexDirection="column"
      flexShrink={0}
    >
      {typeof reply === "string" ? <Lines text={reply} /> : null}
      {typeof reply === "object" && "text" in reply ? (
        <Lines text={reply.text} color={COLOR.error} />
      ) : null}
      {typeof reply === "object" && "rows" in reply ? <Rows rows={reply.rows} /> : null}
    </box>
  );
}

/**
 * One text per line: a long line wraps within itself, and a line that is only a link (a
 * sign-in or usage address) is never joined to other words (#36).
 */
function Lines({ text, color }: { text: string; color?: string }) {
  return (
    <>
      {text.split("\n").map((line, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: lines of a fixed text
        <text key={i} {...fg(color ?? (isLink(line) ? COLOR.link : undefined))}>
          {line || " "}
        </text>
      ))}
    </>
  );
}

const isLink = (line: string) => /^https?:\/\/\S+$/.test(line.trim());

/** Two columns: a wrapped description stays under its own column (#36). */
function Rows({ rows }: { rows: [string, string][] }) {
  const width = Math.min(32, Math.max(...rows.map(([left]) => left.length)) + 2);
  return (
    <>
      {rows.map(([left, right], i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: rows of a fixed table
        <box key={i} flexDirection="row" flexShrink={0}>
          <box width={width} flexShrink={0}>
            <text fg={COLOR.accent}>{left || " "}</text>
          </box>
          <box flexGrow={1} flexShrink={1}>
            <text fg={COLOR.dim}>{right || " "}</text>
          </box>
        </box>
      ))}
    </>
  );
}
