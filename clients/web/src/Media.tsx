import { dollarWords, limitAsks, type MediaClient, reasonOf } from "@enzo/chat";
import type { MediaOverview } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";

/** The most a day can be set to, as the gateway allows. */
const MAX_USD = 1000;

/**
 * Images and videos (ADR 0045): what they cost today against the daily limit, and the limit
 * itself. Lowering it is done at once; raising it or turning it off asks first, since it lets
 * Enzo spend more with the user's accounts.
 */
export function Media({ client }: { client: MediaClient }) {
  const [media, setMedia] = useState<MediaOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [amount, setAmount] = useState("");
  /** A raise (a number) or turning it off (null) waiting for the user's yes. */
  const [asking, setAsking] = useState<{ to: number | null } | null>(null);

  useEffect(() => {
    let live = true;
    client.media().then(
      (m) => live && setMedia(m),
      (e: unknown) => live && setError(`Couldn't load images and videos: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const apply = async (to: number | null) => {
    setAsking(null);
    setError(null);
    try {
      setMedia(await client.setMediaLimit(to));
      setDone(to === null ? "Daily limit turned off." : `Daily limit set to ${dollarWords(to)}.`);
      setAmount("");
    } catch (e: unknown) {
      setError(`Couldn't change the limit: ${reasonOf(e)}`);
    }
  };

  const choose = (to: number | null) => {
    setDone(null);
    if (media && limitAsks(media.limit_usd, to)) setAsking({ to });
    else void apply(to);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const dollars = Number(amount.trim().replace(/^\$/, ""));
    if (!amount.trim() || !Number.isFinite(dollars) || dollars < 0 || dollars > MAX_USD) {
      setError(`The limit is an amount in dollars, from $0 to $${MAX_USD}.`);
      return;
    }
    choose(dollars);
  };

  return (
    <section className="settings media" aria-label="Images and videos">
      <h2>Images and videos</h2>
      {media === null && !error && <p className="muted">Loading…</p>}
      {media && (
        <>
          <p className="spend">
            Today: <strong>{dollarWords(media.spent_today_usd)}</strong>
            {media.limit_usd === null
              ? " (no daily limit)"
              : ` of your ${dollarWords(media.limit_usd)} daily limit${media.limit_chosen ? "" : " (Enzo's default)"}`}
          </p>
          <p className="muted">
            {media.made_today} made today
            {media.unknown_costs_today > 0
              ? `, ${media.unknown_costs_today} with no known cost`
              : ""}
            . Each one shows its cost and asks you first.
          </p>
          {media.makers.length > 0 && (
            <ul className="makers">
              {media.makers.map((m) => (
                <li key={m.name} className="maker">
                  <BrandMark name={m.provider} label={m.account} />
                  <span className="maker-text">
                    <strong>{m.model}</strong>
                    <small>
                      {m.kind === "image" ? "Images" : "Videos"} · {m.account}
                    </small>
                  </span>
                  <span
                    className={m.available && m.connected ? "state-word working" : "state-word"}
                    title={m.note ?? undefined}
                  >
                    {!m.available ? "Not available" : m.connected ? "Ready" : "Not connected"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      {asking ? (
        <fieldset className="spend-more" aria-label="Spend more?">
          <p>
            {asking.to === null
              ? "Turn the daily limit off? Enzo could then spend any amount a day on images and videos with your accounts (each one still asks first)."
              : `Raise the daily limit to ${dollarWords(asking.to)}? Enzo could then spend up to that a day on images and videos with your accounts.`}
          </p>
          <div className="buttons">
            <button type="button" className="primary" onClick={() => void apply(asking.to)}>
              {asking.to === null ? "Turn it off" : "Raise it"}
            </button>
            <button type="button" onClick={() => setAsking(null)}>
              Cancel
            </button>
          </div>
        </fieldset>
      ) : (
        media && (
          <form onSubmit={submit}>
            <input
              aria-label="Daily limit in dollars"
              placeholder="Daily limit, e.g. 5"
              inputMode="decimal"
              autoComplete="off"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
            <button type="submit" disabled={!amount.trim()}>
              Set limit
            </button>
            {media.limit_usd !== null && (
              <button type="button" onClick={() => choose(null)}>
                No limit
              </button>
            )}
          </form>
        )
      )}
    </section>
  );
}
