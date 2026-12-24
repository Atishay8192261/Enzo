import { type WaitingItem, waitingWords } from "@enzo/chat";
import { type KeyboardEvent, type PointerEvent, useRef, useState } from "react";

const move = (ids: string[], id: string, to: number): string[] => {
  const rest = ids.filter((i) => i !== id);
  return [...rest.slice(0, to), id, ...rest.slice(to)];
};

/**
 * What the user sent while Enzo works and he has not started on (ADR 0117), in the order it goes:
 * edit or remove any, drag one by its handle (or move it with ↑ and ↓ there), send the first now.
 */
export function Waiting({
  items,
  streaming,
  onSendNow,
  onSendAgain,
  onEdit,
  onRemove,
  onReorder,
}: {
  items: readonly WaitingItem[];
  streaming: boolean;
  onSendNow: () => void;
  onSendAgain: (id: string) => void;
  onEdit: (id: string) => void;
  onRemove: (id: string) => void;
  onReorder: (order: string[]) => void;
}) {
  const list = useRef<HTMLOListElement>(null);
  // While one is dragged: which, and the order as it would be if it were dropped now.
  const [drag, setDrag] = useState<{ id: string; order: string[] } | null>(null);
  const ids = items.map((i) => i.id);
  const order = drag
    ? [
        ...drag.order.filter((id) => ids.includes(id)),
        ...ids.filter((id) => !drag.order.includes(id)),
      ]
    : ids;
  const rows = order.flatMap((id) => items.find((i) => i.id === id) ?? []);

  /** Where a row dropped at this height goes: after every other row whose middle is above it. */
  const placeAt = (id: string, y: number): number =>
    [...(list.current?.children ?? [])].filter((row) => {
      const { top, height } = row.getBoundingClientRect();
      return row.getAttribute("data-id") !== id && y > top + height / 2;
    }).length;

  const grab = (id: string) => (e: PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDrag({ id, order: ids });
  };
  const pull = (e: PointerEvent<HTMLButtonElement>) => {
    if (drag) setDrag({ id: drag.id, order: move(order, drag.id, placeAt(drag.id, e.clientY)) });
  };
  const drop = () => {
    if (drag && order.join() !== ids.join()) onReorder(order);
    setDrag(null);
  };
  const step = (id: string) => (e: KeyboardEvent<HTMLButtonElement>) => {
    const by = e.key === "ArrowUp" ? -1 : e.key === "ArrowDown" ? 1 : 0;
    const to = ids.indexOf(id) + by;
    if (!by || to < 0 || to >= ids.length) return;
    e.preventDefault();
    onReorder(move(ids, id, to));
  };

  return (
    <section className="waiting" aria-label="Waiting messages">
      <h4>Waiting ({items.length})</h4>
      <ol ref={list}>
        {rows.map((item, i) => (
          <li key={item.id} data-id={item.id} data-dragged={drag?.id === item.id || undefined}>
            <button
              type="button"
              className="ghost grip"
              aria-label={`Move “${item.text}”`}
              title="Drag to move, or use ↑ and ↓"
              disabled={items.length < 2 || item.unsent !== undefined}
              onPointerDown={grab(item.id)}
              onPointerMove={pull}
              onPointerUp={drop}
              onPointerCancel={() => setDrag(null)}
              onKeyDown={step(item.id)}
            >
              <span aria-hidden="true">⋮⋮</span>
            </button>
            <span className="what">
              <b>{item.text || "Image"}</b>
              <small data-unsent={item.unsent !== undefined || undefined}>
                {waitingWords(item, streaming)}
              </small>
            </span>
            <span className="actions">
              {item.unsent !== undefined ? (
                <button type="button" className="ghost" onClick={() => onSendAgain(item.id)}>
                  Send again
                </button>
              ) : (
                i === 0 &&
                streaming && (
                  <button type="button" className="ghost" onClick={onSendNow}>
                    Send now
                  </button>
                )
              )}
              <button type="button" className="ghost" onClick={() => onEdit(item.id)}>
                Edit
              </button>
              <button type="button" className="ghost" onClick={() => onRemove(item.id)}>
                Remove
              </button>
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
