import {
  dailyLimitWords,
  dayWords,
  localZone,
  reasonOf,
  type SpendingClient,
  spendTokens,
  spendWords,
  spentChatName,
  typedLimit,
} from "@enzo/chat";
import type { DailyLimit, Spending as Report, Spend } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";

/**
 * What Enzo spent with the user's accounts across every chat (spec §13, ADR 0055): today, the
 * last 7 and 30 days, what it did on its own, by model, the chats that cost most and by day.
 * Days end at this browser's midnight. An unknown price is said, never shown as $0.
 */
export function Spending({ client }: { client: SpendingClient }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    client.spending(localZone() ?? "UTC").then(
      (r) => live && setReport(r),
      (e: unknown) => live && setError(`Couldn't load what Enzo spent: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const line = (s: Spend) => `${spendWords(s)} · ${spendTokens(s)}`;

  return (
    <section className="settings spending" aria-label="Spending">
      <h2>Spending</h2>
      <p className="muted">What Enzo spent with your accounts, across every chat.</p>
      {error && <p role="alert">{error}</p>}
      <Limit client={client} />
      {report === null && !error && <p className="muted">Loading…</p>}
      {report?.total.calls === 0 && (
        <p className="muted">Enzo has not used a model in the last {report.days} days.</p>
      )}
      {report && report.total.calls > 0 && (
        <>
          <dl className="spend-totals">
            <dt>Today</dt>
            <dd>{line(report.today)}</dd>
            <dt>Last 7 days</dt>
            <dd>{line(report.week)}</dd>
            <dt>Last {report.days} days</dt>
            <dd>{line(report.total)}</dd>
            {report.by_enzo.calls > 0 && (
              <>
                <dt>On its own</dt>
                <dd>
                  {spendWords(report.by_enzo)} <small>(scheduled tasks, watches, helpers)</small>
                </dd>
              </>
            )}
          </dl>
          <h3>By model</h3>
          <ul className="project-list">
            {report.per_model.map((m) => (
              <li key={`${m.provider}/${m.model}`} className="project">
                <div>
                  <strong>{m.model}</strong>
                  <small>
                    {m.provider} · {line(m.spend)}
                  </small>
                </div>
              </li>
            ))}
          </ul>
          <h3>Chats that cost most</h3>
          <ul className="project-list">
            {report.top_chats.map((c) => (
              <li key={c.id ?? (c.deleted ? "deleted" : "temporary")} className="project">
                <div>
                  <strong>
                    {spentChatName(c)}
                    {c.by_enzo && <small className="inline"> Enzo's own</small>}
                  </strong>
                  <small>{spendWords(c.spend)}</small>
                </div>
              </li>
            ))}
          </ul>
          <h3>By day (last 7 days)</h3>
          <ul className="project-list">
            {report.per_day.slice(0, 7).map((d) => (
              <li key={d.day} className="project">
                <div>
                  <strong>{dayWords(d.day)}</strong>
                  <small>{line(d.spend)}</small>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** The most Enzo spends in a day before it pauses and asks (ADR 0125). */
function Limit({ client }: { client: SpendingClient }) {
  const [limit, setLimit] = useState<DailyLimit | null>(null);
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    client.dailyLimit?.().then(
      (l) => live && setLimit(l),
      (e: unknown) => live && setError(`Couldn't load the daily limit: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const to = typedLimit(amount);
    if (to === undefined) return setError("Type dollars from 0 to 1000, or off.");
    setError(null);
    client.setDailyLimit?.(to).then(
      (l) => {
        setLimit(l);
        setAmount("");
      },
      (e: unknown) => setError(`Couldn't change the limit: ${reasonOf(e)}`),
    );
  };

  return (
    <form onSubmit={submit}>
      {limit && <p>{dailyLimitWords(limit)}</p>}
      {error && <p role="alert">{error}</p>}
      {limit && (
        <>
          <input
            aria-label="Daily limit in dollars, or off"
            placeholder="Dollars a day, or off"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
          <button type="submit">Change limit</button>
        </>
      )}
    </form>
  );
}
