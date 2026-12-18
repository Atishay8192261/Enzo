import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

/** One widget on Home: its key, its title (for the controls' names), and whether it spans the row. */
export interface Widget {
  key: string;
  title: string;
  wide: boolean;
}

/** Moves `key` to `index` in `order`. */
export function moved(order: string[], key: string, index: number): string[] {
  const rest = order.filter((k) => k !== key);
  rest.splice(Math.max(0, Math.min(index, rest.length)), 0, key);
  return rest;
}

const still = () =>
  typeof window !== "undefined" &&
  typeof window.matchMedia === "function" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Home's widgets on a grid that packs them like blocks. In Arrange mode each one gets a grip to
 * drag it (the others make room as it passes, and it settles into the nearest place on drop),
 * arrow keys on the grip to move it one place, a size switch and Hide. `onArrange` gets the
 * new order and the wide keys once a move ends; nothing is saved while the pointer is down.
 */
export function WidgetGrid({
  widgets,
  editing,
  render,
  onArrange,
  onHide,
}: {
  widgets: Widget[];
  editing: boolean;
  render: (key: string) => ReactNode;
  onArrange: (order: string[], wide: string[]) => void;
  onHide: (key: string) => void;
}) {
  const [dragging, setDragging] = useState<string | null>(null);
  // While a drag runs, its own order; otherwise the one Home gave.
  const [live, setLive] = useState<string[] | null>(null);
  const [said, setSaid] = useState("");
  const tiles = useRef(new Map<string, HTMLElement>());
  const before = useRef(new Map<string, DOMRect>());

  const byKey = new Map(widgets.map((w) => [w.key, w]));
  const order = (live ?? widgets.map((w) => w.key)).filter((k) => byKey.has(k));
  const wide = () => widgets.filter((w) => w.wide).map((w) => w.key);

  // Each tile glides from where it was to its new place (a small FLIP), so a move reads as a
  // move, not a jump. Off when the user asks for less motion.
  const remember = () => {
    before.current = new Map(
      [...tiles.current].map(([k, el]) => [k, el.getBoundingClientRect()] as const),
    );
  };
  const orderKey = order.join("\n");
  const wideKey = wide().join("\n");
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs when the arrangement changes
  useLayoutEffect(() => {
    const was = before.current;
    before.current = new Map();
    if (was.size === 0 || still()) return;
    for (const [k, el] of tiles.current) {
      const from = was.get(k);
      if (!from || typeof el.animate !== "function") continue;
      const to = el.getBoundingClientRect();
      const dx = from.left - to.left;
      const dy = from.top - to.top;
      if (dx === 0 && dy === 0) continue;
      el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], {
        duration: 220,
        easing: "cubic-bezier(0.2, 0.8, 0.2, 1)",
      });
    }
  }, [orderKey, wideKey]);

  const place = (key: string, next: string[]) => {
    remember();
    const at = next.indexOf(key);
    setSaid(`${byKey.get(key)?.title ?? "Widget"} moved to place ${at + 1} of ${next.length}.`);
  };

  const step = (key: string, by: number) => {
    const at = order.indexOf(key);
    const next = moved(order, key, at + by);
    if (next.join("\n") === orderKey) return;
    place(key, next);
    onArrange(next, wide());
  };

  const start = (key: string, e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    setDragging(key);
    setLive(order);
  };
  const liveRef = useRef<string[] | null>(null);
  liveRef.current = live;
  const over = (e: PointerEvent) => {
    const now = liveRef.current;
    if (!dragging || !now) return;
    // Where each tile sits in the layout, not where it is drawn: a tile still gliding to its
    // new place, or the lifted one, would otherwise be hit in the wrong spot.
    let target: string | undefined;
    for (const [k, el] of tiles.current) {
      if (k === dragging) continue;
      const grid = el.offsetParent?.getBoundingClientRect();
      if (!grid) continue;
      const x = e.clientX - grid.left - el.offsetLeft;
      const y = e.clientY - grid.top - el.offsetTop;
      if (x >= 0 && y >= 0 && x <= el.offsetWidth && y <= el.offsetHeight) target = k;
    }
    if (!target) return;
    const next = moved(now, dragging, now.indexOf(target));
    if (next.join("\n") === now.join("\n")) return;
    remember();
    liveRef.current = next;
    setLive(next);
  };
  const drop = () => {
    if (!dragging) return;
    const next = liveRef.current ?? order;
    const changed = next.join("\n") !== widgets.map((w) => w.key).join("\n");
    if (changed) {
      place(dragging, next);
      onArrange(next, wide());
    }
    setDragging(null);
    setLive(changed ? next : null);
  };
  // The drag follows the pointer on the whole window: moving a tile in the page drops a
  // pointer capture, and the pointer can leave the grip.
  const handlers = useRef({ over, drop });
  handlers.current = { over, drop };
  useEffect(() => {
    if (!dragging) return;
    const move = (e: PointerEvent) => handlers.current.over(e);
    const end = () => handlers.current.drop();
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  }, [dragging]);
  // Once Home has the new order, the grid follows Home again.
  const homeOrder = widgets.map((w) => w.key).join("\n");
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when Home's order changes
  useLayoutEffect(() => {
    if (!dragging) setLive(null);
  }, [homeOrder]);

  return (
    <div className={editing ? "widget-grid editing" : "widget-grid"}>
      {order.map((key) => {
        const w = byKey.get(key) as Widget;
        return (
          <div
            key={key}
            data-widget={key}
            className={["widget", w.wide && "wide", dragging === key && "dragging"]
              .filter(Boolean)
              .join(" ")}
            ref={(el) => {
              if (el) tiles.current.set(key, el);
              else tiles.current.delete(key);
            }}
          >
            {editing && (
              <div className="widget-bar">
                <button
                  type="button"
                  className="widget-grip"
                  aria-label={`Move ${w.title}`}
                  title="Drag, or use the arrow keys"
                  onPointerDown={(e) => start(key, e)}
                  onKeyDown={(e) => {
                    const by =
                      e.key === "ArrowUp" || e.key === "ArrowLeft"
                        ? -1
                        : e.key === "ArrowDown" || e.key === "ArrowRight"
                          ? 1
                          : 0;
                    if (by === 0) return;
                    e.preventDefault();
                    step(key, by);
                  }}
                >
                  <svg viewBox="0 0 12 16" width="12" height="16" aria-hidden="true">
                    {[3, 8, 13].map((y) => (
                      <g key={y}>
                        <circle cx="3.5" cy={y} r="1.4" />
                        <circle cx="8.5" cy={y} r="1.4" />
                      </g>
                    ))}
                  </svg>
                </button>
                <span className="widget-name">{w.title}</span>
                <button
                  type="button"
                  className="widget-size"
                  aria-pressed={w.wide}
                  aria-label={w.wide ? `Make ${w.title} narrow` : `Make ${w.title} wide`}
                  onClick={() => {
                    remember();
                    const next = w.wide ? wide().filter((k) => k !== key) : [...wide(), key];
                    onArrange(order, next);
                  }}
                >
                  {w.wide ? "Narrow" : "Wide"}
                </button>
                <button
                  type="button"
                  className="widget-hide"
                  aria-label={`Hide ${w.title}`}
                  onClick={() => {
                    remember();
                    onHide(key);
                  }}
                >
                  ×
                </button>
              </div>
            )}
            <div className="widget-body" inert={editing || undefined}>
              {render(key)}
            </div>
          </div>
        );
      })}
      <p className="sr-only" role="status" aria-live="polite">
        {said}
      </p>
    </div>
  );
}
