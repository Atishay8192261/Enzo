import { LOGIN_METHODS, type LoginsClient, MIN_PASSPHRASE, reasonOf } from "@enzo/chat";
import type { LoginMethod, LoginVault } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";

/** "figma.com" from "https://www.figma.com/login": the site as people say it. */
export function siteName(site: string): string {
  try {
    return new URL(site).hostname.replace(/^www\./, "");
  } catch {
    return site;
  }
}

/**
 * Saved logins (ADR 0093): sign-in details Enzo can fill into a website in its own browser, on
 * that exact site, after you approve each use. They are sealed under a passphrase only you know.
 * A passphrase or password is read from its box, sent once and cleared: it is never kept here.
 */
export function Logins({ client }: { client: LoginsClient }) {
  const [vault, setVault] = useState<LoginVault | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [site, setSite] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [method, setMethod] = useState<LoginMethod>("password");
  /** The login whose Delete was pressed: it asks first, since a deleted login can't come back. */
  const [forgetting, setForgetting] = useState<string | null>(null);
  const withPassword = method === "password";

  useEffect(() => {
    let live = true;
    client.logins().then(
      (v) => live && setVault(v),
      (e: unknown) => live && setError(`Couldn't load logins: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const act = async (change: () => Promise<LoginVault>) => {
    setError(null);
    try {
      setVault(await change());
    } catch (e) {
      setError(reasonOf(e));
    }
  };

  const open = (e: FormEvent) => {
    e.preventDefault();
    const typed = passphrase;
    setPassphrase(""); // gone from the page whatever comes back
    void act(() => (vault?.set_up ? client.loginsUnlock(typed) : client.loginsSetup(typed)));
  };

  const add = async (e: FormEvent) => {
    e.preventDefault();
    const [typedSite, typedName, typedPassword] = [site.trim(), username.trim(), password];
    setPassword("");
    setError(null);
    try {
      // Only a password login keeps a password; the others sign in with the site's own button.
      await client.loginAdd(typedSite, typedName, withPassword ? typedPassword : "", method);
      setSite("");
      setUsername("");
      setVault(await client.logins());
    } catch (err) {
      setError(reasonOf(err));
    }
  };

  const setUp = vault?.set_up ?? false;
  return (
    <section className="settings logins" aria-label="Logins">
      <h2>Logins</h2>
      <p className="muted">
        Enzo fills a saved sign-in only on its own site, and asks you first. It never sees the
        password. A lost passphrase can't be recovered.
      </p>
      {vault && !vault.unlocked && (
        <form onSubmit={open} className="quiet-form vault-form">
          <label>
            {setUp
              ? "Vault passphrase"
              : `Choose a vault passphrase (${MIN_PASSPHRASE}+ characters)`}
            <input
              type="password"
              autoComplete="off"
              value={passphrase}
              onChange={(e) => setPassphrase(e.target.value)}
            />
          </label>
          <span className="quiet-actions">
            <button type="submit" disabled={!passphrase}>
              {setUp ? "Unlock" : "Set up"}
            </button>
          </span>
        </form>
      )}
      {vault?.unlocked && (
        <>
          <p className="logins-open">
            <span className="state-word working">Unlocked</span>
            <small>Locks after 15 idle minutes.</small>
            <button
              type="button"
              className="ghost"
              onClick={() => void act(() => client.loginsLock())}
            >
              Lock now
            </button>
          </p>
          <form onSubmit={(e) => void add(e)} className="quiet-form">
            <label>
              Site
              <input
                type="url"
                placeholder="https://example.com"
                value={site}
                onChange={(e) => setSite(e.target.value)}
              />
            </label>
            <fieldset className="login-method">
              <legend>Signs in with</legend>
              {(Object.keys(LOGIN_METHODS) as LoginMethod[]).map((m) => (
                <label key={m} className={m === method ? "on" : undefined}>
                  <input
                    type="radio"
                    name="login-method"
                    value={m}
                    checked={m === method}
                    onChange={() => {
                      setMethod(m);
                      if (m !== "password") setPassword("");
                    }}
                  />
                  {LOGIN_METHODS[m]}
                </label>
              ))}
            </fieldset>
            <label>
              {withPassword ? "Username or email" : `${LOGIN_METHODS[method]} account email`}
              <input value={username} onChange={(e) => setUsername(e.target.value)} />
            </label>
            {withPassword ? (
              <label>
                Password
                <input
                  type="password"
                  autoComplete="off"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
            ) : (
              <p className="muted">
                {method === "email_code"
                  ? "No password is kept. Enzo asks the site to email a code, and asks you before it signs in."
                  : `No password is kept. Enzo uses the site's "Sign in with ${LOGIN_METHODS[method]}" button, and asks you first.`}
              </p>
            )}
            <span className="quiet-actions">
              <button
                type="submit"
                disabled={!site.trim() || !username.trim() || (withPassword && !password)}
              >
                Save login
              </button>
            </span>
          </form>
        </>
      )}
      {vault && vault.logins.length > 0 && (
        <ul aria-label="Saved logins" className="saved-logins">
          {vault.logins.map((l) => {
            const name = siteName(l.site);
            const how = LOGIN_METHODS[l.method ?? "password"];
            const question = `Delete the login for ${name}?`;
            return (
              <li key={l.id} className="saved-login">
                <BrandMark name={name} label={name} />
                <span className="saved-login-text">
                  <strong title={l.site}>{name}</strong>
                  <small title={`${l.username} · ${how}`}>
                    {l.username} · {how}
                  </small>
                </span>
                {forgetting === l.id ? (
                  <fieldset className="confirm" aria-label={question}>
                    <span>{question}</span>{" "}
                    <button
                      type="button"
                      className="danger"
                      onClick={() => {
                        setForgetting(null);
                        void act(() => client.loginDelete(l.id));
                      }}
                    >
                      Delete
                    </button>
                    <button type="button" onClick={() => setForgetting(null)}>
                      Keep
                    </button>
                  </fieldset>
                ) : (
                  <button
                    type="button"
                    className="ghost"
                    aria-label={`Delete ${l.username} on ${l.site}`}
                    onClick={() => setForgetting(l.id)}
                  >
                    Delete
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {vault?.set_up && vault.logins.length === 0 && <p className="muted">No saved logins.</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
