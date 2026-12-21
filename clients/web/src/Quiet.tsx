import { inOrder, QUIET_DAYS, QUIET_KINDS, type QuietClient, reasonOf } from "@enzo/chat";
import type { QuietHours } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";

const dayName = (day: string) => day.charAt(0).toUpperCase() + day.slice(1);

/**
 * One short line on what is set now. It names the hours only when they are on, so it never says
 * "off" above a form that shows times (the form shows the hours you would turn on). Feed-only kinds
 * are left out: their boxes below say it.
 */
export function quietLine(q: QuietHours): string {
  const parts = [
    q.start && q.end ? `${q.start}-${q.end}` : null,
    q.days.length > 0 ? `on ${q.days.map(dayName).join(", ")}` : null,
  ].filter(Boolean);
  if (parts.length === 0) return "Off: Enzo can notify you at any time.";
  const waiting = q.held > 0 ? ` ${q.held} waiting for the morning.` : "";
  return `Quiet ${parts.join(" and ")}: reports wait in the Feed, reminders still notify.${waiting}`;
}

/**
 * Quiet hours (ADR 0071) and nudge controls (ADR 0095): when Enzo's own reports make no
 * notification (a window each night, whole days of the week), and which kinds of report never do.
 * They still reach the chat and the Feed, and one note comes when the quiet ends. Reminders still
 * notify.
 */
export function Quiet({ client }: { client: QuietClient }) {
  const [quiet, setQuiet] = useState<QuietHours | null>(null);
  const [start, setStart] = useState("22:00");
  const [end, setEnd] = useState("07:30");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    client.quiet().then(
      (q) => {
        if (!live) return;
        setQuiet(q);
        if (q.start && q.end) {
          setStart(q.start);
          setEnd(q.end);
        }
      },
      (e: unknown) => live && setError(`Couldn't load quiet hours: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const act = async (change: () => Promise<QuietHours>) => {
    setError(null);
    try {
      setQuiet(await change());
    } catch (e) {
      setError(reasonOf(e));
    }
  };

  const save = (e: FormEvent) => {
    e.preventDefault();
    void act(() => client.setQuiet(start, end));
  };

  const toggle = (all: readonly string[], on: string[], name: string) =>
    inOrder(all, on.includes(name) ? on.filter((n) => n !== name) : [...on, name]);

  return (
    <section className="settings quiet" aria-label="Quiet hours">
      <h2>Quiet hours</h2>
      {quiet && <p className="muted">{quietLine(quiet)}</p>}
      <form onSubmit={save} className="quiet-form">
        <label>
          From
          <input type="time" value={start} onChange={(e) => setStart(e.target.value)} required />
        </label>
        <label>
          to
          <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} required />
        </label>
        <span className="quiet-actions">
          <button type="submit">{quiet && !quiet.start ? "Turn on" : "Save"}</button>
          {quiet && (quiet.start || quiet.days.length > 0 || quiet.feed_only.length > 0) && (
            <button
              type="button"
              className="ghost"
              onClick={() => void act(() => client.quietOff())}
            >
              Turn off
            </button>
          )}
        </span>
      </form>
      {quiet && (
        <>
          <fieldset className="quiet-group">
            <legend>Quiet days</legend>
            <p className="muted quiet-note">Whole days with no notifications, on your clock.</p>
            {QUIET_DAYS.map((day) => (
              <label key={day} className="quiet-pick">
                <input
                  type="checkbox"
                  checked={quiet.days.includes(day)}
                  onChange={() =>
                    void act(() => client.setQuietDays(toggle(QUIET_DAYS, quiet.days, day)))
                  }
                />
                {dayName(day)}
              </label>
            ))}
          </fieldset>
          <fieldset className="quiet-group">
            <legend>Feed only</legend>
            <p className="muted quiet-note">
              These reach the Feed and their chat, but never make a notification or a phone ping, at
              any hour.
            </p>
            {QUIET_KINDS.map((kind) => (
              <label key={kind.name} className="quiet-pick">
                <input
                  type="checkbox"
                  checked={quiet.feed_only.includes(kind.name)}
                  onChange={() =>
                    void act(() =>
                      client.setQuietFeedOnly(
                        toggle(
                          QUIET_KINDS.map((k) => k.name),
                          quiet.feed_only,
                          kind.name,
                        ),
                      ),
                    )
                  }
                />
                {kind.words}
              </label>
            ))}
          </fieldset>
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
