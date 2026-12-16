import { type QuietClient, reasonOf } from "@enzo/chat";
import type { PhonePings } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";

/**
 * Phone pings (ADR 0083): the phone hears that Enzo has something ("Enzo has a reminder", "An
 * approval is waiting"), never what. The topic is a secret: whoever has it can read the pings.
 */
export function Phone({ client }: { client: QuietClient }) {
  const [phone, setPhone] = useState<PhonePings | null>(null);
  const [server, setServer] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    client.phone().then(
      (p) => {
        if (!live) return;
        setPhone(p);
        if (p.server !== "https://ntfy.sh") setServer(p.server);
      },
      (e: unknown) => live && setError(`Couldn't load phone pings: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const act = async (change: () => Promise<PhonePings>) => {
    setError(null);
    setNote(null);
    try {
      setPhone(await change());
    } catch (e) {
      setError(reasonOf(e));
    }
  };

  const on = (e: FormEvent) => {
    e.preventDefault();
    void act(() => client.phoneOn(server.trim() || undefined));
  };

  const test = async () => {
    setError(null);
    try {
      setNote(
        (await client.phoneTest())
          ? "Test ping sent: it should show on your phone now."
          : "The test ping did not go out: check the ntfy server, then try again.",
      );
    } catch (e) {
      setError(reasonOf(e));
    }
  };

  return (
    <section className="settings phone" aria-label="Phone">
      <h2>Phone</h2>
      <p className="muted">
        Pings on your phone through the ntfy app, with no content: “Enzo has a reminder”, “An
        approval is waiting” or “Enzo has an update”. Open Enzo to see what.
      </p>
      {phone?.on && phone.topic && (
        <>
          <p>
            In the ntfy app, subscribe to this topic on {phone.server}. Keep it secret: anyone with
            it can read the pings.
          </p>
          <p>
            <code>{phone.topic}</code>
          </p>
          {phone.subscribe && (
            <p>
              <a href={phone.subscribe} target="_blank" rel="noreferrer">
                Open the subscribe link
              </a>
            </p>
          )}
        </>
      )}
      <form onSubmit={on} className="quiet-form">
        <label>
          Your own ntfy server (optional)
          <input
            type="url"
            placeholder="https://ntfy.sh"
            value={server}
            onChange={(e) => setServer(e.target.value)}
          />
        </label>
        <span className="quiet-actions">
          <button type="submit">{phone?.on ? "Save" : "Turn on"}</button>
          {phone?.on && (
            <>
              <button type="button" className="ghost" onClick={() => void test()}>
                Send a test ping
              </button>
              <button
                type="button"
                className="ghost"
                onClick={() => void act(() => client.phoneOff())}
              >
                Turn off
              </button>
            </>
          )}
        </span>
      </form>
      {note && <p className="muted">{note}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
