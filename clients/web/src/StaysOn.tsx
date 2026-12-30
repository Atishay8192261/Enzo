import { reasonOf } from "@enzo/chat";
import type { GatewayClient } from "@enzo/sdk";
import { useEffect, useState } from "react";

export type StaysOnClient = Pick<GatewayClient, "staysOn" | "setStaysOn">;

/** The one switch for an Enzo that stays on with no window open (ADR 0134). */
export function StaysOn({ client }: { client: StaysOnClient }) {
  const [on, setOn] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    client.staysOn().then(setOn, () => {
      // offline or an older gateway: no switch
    });
  }, [client]);
  if (on === null) return null;
  const flip = () => {
    setError(null);
    client.setStaysOn(!on).then(setOn, (e: unknown) => setError(reasonOf(e)));
  };
  return (
    <section className="settings" aria-label="Background">
      <label className="quiet-pick">
        <input type="checkbox" checked={on} onChange={flip} />
        Keep Enzo on in the background
      </label>
      <p className="muted quiet-note">
        {on
          ? "Reminders and jobs run when no window is open, and after a restart."
          : "Enzo runs only while it is open. Reminders wait until then."}
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
