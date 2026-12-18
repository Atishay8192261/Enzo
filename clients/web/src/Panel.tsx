import type { Panel, PanelBlock, PanelRow } from "@enzo/sdk";
import { type HTMLAttributes, type ReactNode, useEffect, useId, useRef, useState } from "react";

/**
 * Panels (ADR 0101): cards drawn from data, never code. Every string is text (React escapes it);
 * `**bold**` is the only markup a panel's words carry, and it is read here, not by a Markdown
 * parser, so nothing else a block holds can become a link, an image or a tag.
 */

/** Two-tone text: the plain parts dim, the `**bold**` parts bright. */
export function TwoTone({ text }: { text: string }) {
  const parts = text.split(/\*\*(.+?)\*\*/g);
  return (
    <>
      {parts.map((part, i) =>
        // Odd places are what sat between the asterisks.
        // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one fixed string
        i % 2 === 1 ? <b key={i}>{part}</b> : <span key={i}>{part}</span>,
      )}
    </>
  );
}

const finite = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n);

function Summary({ text }: { text: string }) {
  return (
    <p className="pb pb-summary">
      <TwoTone text={text} />
    </p>
  );
}

function Stat({ block }: { block: Extract<PanelBlock, { type: "stat" }> }) {
  const { change } = block;
  return (
    <div className="pb pb-stat">
      <span className="value">{block.value}</span>
      <span className="label">{block.label}</span>
      {change && <Change change={change} />}
    </div>
  );
}

function Change({ change }: { change: { direction: "up" | "down"; text: string } }) {
  return (
    <span className="change">
      <span aria-hidden="true">{change.direction === "up" ? "↑" : "↓"}</span>
      <span className="sr-only">{change.direction === "up" ? "Up " : "Down "}</span>
      {change.text}
    </span>
  );
}

/** A small line through a row's numbers, with a dotted line at the first one (where it started). */
export function Spark({ values }: { values: number[] }) {
  const nums = values.filter(finite);
  if (nums.length < 2) return null;
  const low = Math.min(...nums);
  const span = Math.max(...nums) - low || 1;
  const [w, h, pad] = [64, 24, 2];
  const y = (n: number) => pad + (1 - (n - low) / span) * (h - 2 * pad);
  const points = nums.map((n, i) => `${(i / (nums.length - 1)) * w},${y(n).toFixed(1)}`).join(" ");
  const first = nums[0] as number;
  const last = nums[nums.length - 1] as number;
  return (
    <svg
      className="spark"
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      role="img"
      aria-label={`From ${first} to ${last}`}
    >
      <line className="start" x1="0" x2={w} y1={y(first)} y2={y(first)} />
      <polyline points={points} />
    </svg>
  );
}

function ListBlock({ rows }: { rows: PanelRow[] }) {
  return (
    <ul className="pb pb-list">
      {rows.map((row, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: rows have no id and never move
        <li key={i}>
          <span className="text">
            <span className="title">{row.title}</span>
            {row.detail && <span className="detail">{row.detail}</span>}
          </span>
          {row.spark && <Spark values={row.spark} />}
          {(row.value || row.change) && (
            <span className="end">
              {row.value && <span className="value">{row.value}</span>}
              {row.change && <Change change={row.change} />}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Bars from the middle: right for up, left for down, each against the largest. No red or green. */
function Moves({ block }: { block: Extract<PanelBlock, { type: "moves" }> }) {
  const rows = block.rows.filter((r) => finite(r.value));
  const top = Math.max(...rows.map((r) => Math.abs(r.value)), 0) || 1;
  return (
    <div className="pb pb-moves">
      {block.label && <span className="label">{block.label}</span>}
      <ul>
        {rows.map((r, i) => {
          const part = (Math.abs(r.value) / top) * 50;
          return (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows of one fixed block
            <li key={i} className="move">
              <span className="name">{r.label}</span>
              <span className="track" aria-hidden="true">
                <span
                  className="fill"
                  style={{ left: `${r.value < 0 ? 50 - part : 50}%`, width: `${part}%` }}
                />
              </span>
              <span className="amount">
                {r.text || r.value}
                <span className="sr-only">{r.value < 0 ? " down" : r.value > 0 ? " up" : ""}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Table({ columns, rows }: { columns: string[]; rows: string[][] }) {
  return (
    <table className="pb pb-table">
      <thead>
        <tr>
          {columns.map((c, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: columns of one fixed table
            <th key={i} scope="col">
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, r) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: rows of one fixed table
          <tr key={r}>
            {columns.map((_, c) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: cells of one fixed table
              <td key={c}>{row[c] ?? ""}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Bars({ values, first, last }: { values: number[]; first: string; last: string }) {
  const nums = values.filter(finite);
  const top = Math.max(...nums, 0);
  return (
    <figure className="pb pb-bars" aria-label={`Bars from ${first} to ${last}: ${nums.join(", ")}`}>
      <div className="bars" aria-hidden="true">
        {nums.map((n, i) => (
          <span
            // biome-ignore lint/suspicious/noArrayIndexKey: one bar per number, in order
            key={i}
            className="bar"
            style={{ height: `${top > 0 ? Math.max(4, (Math.max(n, 0) / top) * 100) : 4}%` }}
          />
        ))}
      </div>
      <figcaption aria-hidden="true">
        <span>{first}</span>
        <span>{last}</span>
      </figcaption>
    </figure>
  );
}

function Progress({ label, value, max }: { label: string; value: number; max: number }) {
  const top = finite(max) && max > 0 ? max : 1;
  const now = finite(value) ? Math.min(Math.max(value, 0), top) : 0;
  return (
    <div className="pb pb-progress">
      <div className="line">
        <span className="label">{label}</span>
        <span className="count">
          {now} of {top}
        </span>
      </div>
      <div
        className="track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={top}
        aria-valuenow={now}
      >
        <span className="fill" style={{ width: `${(now / top) * 100}%` }} />
      </div>
    </div>
  );
}

function Tiles({ tiles }: { tiles: { value: string; label: string }[] }) {
  return (
    <ul className="pb pb-tiles">
      {tiles.map((t, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: tiles of one fixed row
        <li key={i}>
          <span className="value">{t.value}</span>
          <span className="label">{t.label}</span>
        </li>
      ))}
    </ul>
  );
}

/** One block, by its kind. A kind this app does not know draws nothing. */
export function Block({ block }: { block: PanelBlock }) {
  switch (block.type) {
    case "summary":
      return <Summary text={block.text} />;
    case "stat":
      return <Stat block={block} />;
    case "list":
      return <ListBlock rows={block.rows} />;
    case "table":
      return <Table columns={block.columns} rows={block.rows} />;
    case "bars":
      return <Bars values={block.values} first={block.first_label} last={block.last_label} />;
    case "progress":
      return <Progress label={block.label} value={block.value} max={block.max} />;
    case "tiles":
      return <Tiles tiles={block.tiles} />;
    case "moves":
      return <Moves block={block} />;
    default:
      return null;
  }
}

/** A 16px icon drawn from the panel's one word; a word this app has no drawing for gets a tile. */
const GLYPHS: Record<string, ReactNode> = {
  goals: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <circle cx="8" cy="8" r="2" />
    </>
  ),
  ideas: <path d="M8 2.5a4 4 0 0 0-2 7.4V11h4V9.9A4 4 0 0 0 8 2.5ZM6.5 13.5h3" />,
  saved: <path d="M4 2.5h8v11L8 10.5l-4 3z" />,
  package: <path d="M2.5 5 8 2.5 13.5 5v6L8 13.5 2.5 11zM2.5 5 8 7.5 13.5 5M8 7.5v6" />,
  sun: (
    <>
      <circle cx="8" cy="8" r="2.8" />
      <path d="M8 1.8v1.4M8 12.8v1.4M1.8 8h1.4M12.8 8h1.4M3.6 3.6l1 1M11.4 11.4l1 1M3.6 12.4l1-1M11.4 4.6l1-1" />
    </>
  ),
  chart: <path d="M2.5 13.5h11M4.5 11V8M8 11V4.5M11.5 11V6.5" />,
  calendar: <path d="M3 4.5h10v8.5H3zM3 7.5h10M5.5 2.5v3M10.5 2.5v3" />,
  mail: <path d="M2.5 4h11v8h-11zM2.5 4.5 8 9l5.5-4.5" />,
  weather: <path d="M4.5 11.5a2.8 2.8 0 0 1 .4-5.6 3.6 3.6 0 0 1 6.9 1 2.3 2.3 0 0 1-.4 4.6z" />,
};

export function PanelIcon({ name }: { name: string }) {
  const glyph = GLYPHS[name] ?? <rect x="3" y="3" width="10" height="10" rx="2.5" />;
  return (
    <svg
      className="panel-icon"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {glyph}
    </svg>
  );
}

const hhmm = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** What the `•••` menu can do, each a call the board makes; a missing one is not offered. */
export interface PanelActions {
  onRefresh?: () => void;
  onEdit?: () => void;
  onMove?: (to: "up" | "down") => void;
  canUp?: boolean;
  canDown?: boolean;
  onRemove?: () => void;
  onHide?: () => void;
  /** The weather panel: forget the shared location. */
  onForget?: () => void;
}

/** The `•••` menu: Escape closes it and gives the focus back to the button. */
function PanelMenu({ title, actions }: { title: string; actions: PanelActions }) {
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLFieldSetElement>(null);
  const id = useId();

  const close = (refocus = true) => {
    setOpen(false);
    setSure(false);
    if (refocus) button.current?.focus();
  };
  // biome-ignore lint/correctness/useExhaustiveDependencies: `close` only reads refs and setters
  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close();
      }
    };
    const onPointer = (e: PointerEvent) => {
      const target = e.target as Node;
      if (!menu.current?.contains(target) && !button.current?.contains(target)) close(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const item = (label: string, run: () => void, disabled = false) => (
    <button
      type="button"
      role="menuitem"
      className="item"
      disabled={disabled}
      onClick={() => {
        run();
        close();
      }}
    >
      {label}
    </button>
  );

  return (
    <div className="panel-menu">
      <button
        ref={button}
        type="button"
        className="more"
        aria-label={`More for ${title}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => (open ? close(false) : setOpen(true))}
      >
        •••
      </button>
      {open && (
        <fieldset
          ref={menu}
          id={id}
          className="menu"
          aria-label={`Menu for ${title}`}
          onKeyDown={(e) => {
            if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
            e.preventDefault();
            const items = [...(menu.current?.querySelectorAll("button:not(:disabled)") ?? [])];
            const at = items.indexOf(document.activeElement as Element);
            const next = (at + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
            (items[next] as HTMLElement | undefined)?.focus();
          }}
        >
          {sure ? (
            <div className="sure" role="alertdialog" aria-label={`Remove ${title}?`}>
              <span>Remove “{title}”?</span>
              <span className="buttons">
                <button
                  type="button"
                  className="keycap"
                  onClick={() => {
                    actions.onRemove?.();
                    close(false);
                  }}
                >
                  Remove
                </button>
                <button type="button" className="keycap" onClick={() => close()}>
                  Keep
                </button>
              </span>
            </div>
          ) : (
            <>
              {actions.onRefresh && item("Refresh", actions.onRefresh)}
              {actions.onEdit && item("Edit", actions.onEdit)}
              {actions.onMove && item("Move up", () => actions.onMove?.("up"), !actions.canUp)}
              {actions.onMove &&
                item("Move down", () => actions.onMove?.("down"), !actions.canDown)}
              {actions.onRemove && (
                <button
                  type="button"
                  role="menuitem"
                  className="item"
                  onClick={() => setSure(true)}
                >
                  Remove
                </button>
              )}
              {actions.onForget && item("Forget my location", actions.onForget)}
              {actions.onHide && item("Hide", actions.onHide)}
            </>
          )}
        </fieldset>
      )}
    </div>
  );
}

/**
 * One panel, built-in or the user's, from its data: a 16px icon, the title, when it was filled
 * (a shimmer while it refreshes) and the `•••` menu, then its blocks. A refresh that failed keeps
 * the last blocks and says why. `preview`: the panel as it would look, with no menu.
 */
export function PanelCard({
  panel,
  actions,
  preview = false,
  empty,
  menu,
  children,
}: {
  panel: Panel;
  actions?: PanelActions;
  preview?: boolean;
  /** Said when there is nothing to draw yet. */
  empty?: ReactNode;
  /** Right-click and long-press handlers: Copy and Reply. */
  menu?: HTMLAttributes<HTMLElement>;
  /** Under the blocks: what only one panel has (the idea box, Add). */
  children?: ReactNode;
}) {
  const filled = panel.refreshed_at && !panel.refreshing ? hhmm(panel.refreshed_at) : null;
  const blocks = Array.isArray(panel.blocks) ? panel.blocks : [];
  return (
    <section
      className={preview ? "hcard bpanel panel-preview" : "hcard bpanel"}
      aria-label={panel.title}
      {...menu}
    >
      <header>
        <PanelIcon name={panel.icon} />
        <h3>{panel.title}</h3>
        {panel.count && panel.count !== "0" && (
          <span className="count-pill" title={`${panel.count} unread`}>
            {panel.count}
            <span className="sr-only"> unread</span>
          </span>
        )}
        {panel.refreshing ? (
          <span className="stamp shimmer" role="status">
            Refreshing…
          </span>
        ) : (
          filled && <time className="stamp">{filled}</time>
        )}
        {actions && <PanelMenu title={panel.title} actions={actions} />}
      </header>
      {blocks.length > 0
        ? blocks.map((block, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: a panel's blocks are one fixed list
            <Block key={i} block={block} />
          ))
        : empty !== undefined
          ? empty
          : !panel.refreshing && <p className="pb pb-empty">Nothing here yet.</p>}
      {panel.state === "failed" && (
        <p className="pb pb-failed" role="status">
          Could not refresh: {panel.reason ?? "no reason given"}
        </p>
      )}
      {children}
    </section>
  );
}
