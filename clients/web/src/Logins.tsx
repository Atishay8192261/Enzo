import { LOGIN_METHODS, type LoginsClient, loginLine, MIN_PASSPHRASE, reasonOf } from "@enzo/chat";
import type { LoginMethod, LoginVault } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";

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
        Save a sign-in so Enzo can fill it into a website in its own browser. It only fills the
        exact site you saved it for, and asks you each time. The passphrase unlocks them; there is
        no way to recover it. Enzo never sees a password, and it locks again after 15 idle minutes.
      </p>
      {vault && !vault.unlocked && (
        <form onSubmit={open} className="quiet-form">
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
          <p>
            Unlocked.{" "}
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
        <ul aria-label="Saved logins">
          {vault.logins.map((l) => (
            <li key={l.id}>
              {loginLine(l)}{" "}
              <button
                type="button"
                className="ghost"
                aria-label={`Delete ${l.username} on ${l.site}`}
                onClick={() => void act(() => client.loginDelete(l.id))}
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
      {vault?.set_up && vault.logins.length === 0 && <p className="muted">No saved logins.</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
