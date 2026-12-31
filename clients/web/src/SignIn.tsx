import {
  type AccountsClient,
  CHATGPT_USAGE_URL,
  GOOGLE_UNREVIEWED,
  reasonOf,
  type SignInResult,
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  withoutLogin,
} from "@enzo/chat";
import type { ProviderConnection } from "@enzo/sdk";
import { type ReactNode, useCallback, useRef, useState } from "react";
import { blankTab, CopyButton, SignInLink, sendTo } from "./SignInTab.tsx";

/** What signing in needs from the gateway, on whichever screen its button is. */
export type SignInClient = Pick<
  AccountsClient,
  | "connections"
  | "startChatGPTSignIn"
  | "chatGPTSignIn"
  | "startGoogleSignIn"
  | "googleSignIn"
  | "setGoogleClient"
  | "startGitHubSignIn"
  | "gitHubSignIn"
> &
  Partial<
    Pick<AccountsClient, "cancelChatGPTSignIn" | "cancelGoogleSignIn" | "cancelGitHubSignIn">
  >;

export interface Notice {
  text: string;
  error?: boolean;
  /** Device-flow code to enter on the provider's verification page. */
  code?: string;
  /** A link the notice points to, e.g. the sign-in page when no tab opened. */
  link?: { href: string; label: string };
  /** A local sign-in address to paste into a separate browser, not a navigation link. */
  googleSignInUrl?: string;
  /** While waiting for a sign-in: the user changed their mind. */
  cancel?: () => void;
  /** The word on that button, when "Cancel" would be wrong: the account is connected already. */
  cancelLabel?: string;
  /** GitHub's page can't come back to this Enzo: sign in by typing a code there instead. */
  useCode?: () => void;
}

/** Where signing in is offered in one press, by the button that offers it. */
export type SignInTo = "chatgpt" | "google" | "github";

/** This browser runs on the computer running Enzo: a sign-in page can send it back there. */
const onThisComputer = () => ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);

/** The gateway's message puts a link on its last line: show it as a link. */
function withLink(text: string, label: string): Notice {
  const [words, ...rest] = text.split("\n");
  const href = rest.at(-1);
  return href?.startsWith("https://")
    ? { text: words ?? text, link: { href, label } }
    : { text, error: true };
}

/** The tab of one sign-in: opened in the click, or the browser blocks it. */
function signInTab(wanted = true) {
  const tab = wanted ? blankTab() : null;
  let sent = false;
  return {
    open(url: string) {
      sendTo(tab, url);
      sent = true;
    },
    /** Closed if it never got a page to show; on the service's own page the browser may refuse. */
    end(cancelled = false) {
      if (!sent || cancelled) tab?.close();
    },
  };
}

/**
 * Every sign-in button in the web app (ADR 0130): one press opens the service's own page in a new
 * tab, says how it goes right there, and leaves the user on the screen they were on.
 */
export function useSignIn(
  client: SignInClient,
  {
    onChange,
    onSignedIn,
    onGoogleSetup,
  }: {
    /** Called after an account action succeeds, so the app can reload what depends on it. */
    onChange?: (() => void) | undefined;
    /** Signed in, with the words for it. */
    onSignedIn?: ((to: SignInTo, text: string) => void) | undefined;
    /** This Enzo has no Google sign-in app: open the steps to make one. */
    onGoogleSetup: () => void;
  },
) {
  const [rows, setRows] = useState<ProviderConnection[] | null>(null);
  /** Why the list of accounts could not be read: said, never an endless "Loading". */
  const [unread, setUnread] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  /** The account the notice is about: it shows beside that account, where the user clicked. */
  const [noticeFor, setNoticeFor] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const latest = useRef(rows);

  const refresh = useCallback(async () => {
    try {
      const now = await client.connections();
      latest.current = now;
      setRows(now);
      setUnread(null);
    } catch (e: unknown) {
      setUnread(reasonOf(e));
    }
  }, [client]);

  /** Do something with an account: it says how it went beside it, and the list is read again. */
  const run = async (provider: string, action: () => Promise<Notice | null>) => {
    setBusy(provider);
    setNoticeFor(provider);
    try {
      setNotice(await action());
      onChange?.();
    } catch (e: unknown) {
      setNotice({ text: reasonOf(e), error: true });
    } finally {
      setBusy(null);
      await refresh();
    }
  };

  /** How a sign-in ended. A cancel is no error. */
  const said = (to: SignInTo, result: SignInResult): Notice => {
    if (result.ok) onSignedIn?.(to, result.text);
    return { text: result.text, error: !result.ok && !result.cancelled };
  };

  const chatGPT = () => {
    const tab = signInTab();
    const stop = new AbortController();
    setNotice({ text: "Opening ChatGPT…" });
    void run("openai", async () => {
      const result = await signInWithChatGPT(client, {
        signal: stop.signal,
        open: tab.open,
        waiting: (url) =>
          setNotice({
            text: "Finish signing in with ChatGPT in the new tab.",
            link: { href: url, label: "Open the sign-in page" },
            cancel: () => stop.abort(),
          }),
      });
      tab.end(result.cancelled);
      return {
        ...said("chatgpt", result),
        ...(result.ok
          ? { link: { href: result.usageUrl ?? CHATGPT_USAGE_URL, label: "Manage usage" } }
          : {}),
      };
    });
  };

  /** Google's own sign-in page. With no sign-in app yet, the steps to make one open instead. */
  const google = (clientFile?: string) => {
    const known = latest.current?.find((r) => r.provider === "google");
    // Not read yet: the tab opens all the same, since only the click itself may open one.
    const tab = signInTab(clientFile !== undefined || !known || known.sign_in_app != null);
    const stop = new AbortController();
    setNotice(null);
    void run("google", async () => {
      try {
        if (clientFile) await client.setGoogleClient(clientFile);
        if (!latest.current) await refresh();
      } catch (e: unknown) {
        tab.end();
        throw e;
      }
      const app = latest.current?.find((r) => r.provider === "google")?.sign_in_app;
      const result = await signInWithGoogle(client, {
        signal: stop.signal,
        open: tab.open,
        waiting: (url) =>
          setNotice({
            text: [
              "Finish signing in with Google in the new tab.",
              ...(app === "enzo" && !clientFile ? [GOOGLE_UNREVIEWED] : []),
              "No tab, or it opened inside another app? Paste this link into a regular browser on the computer running Enzo:",
            ].join(" "),
            googleSignInUrl: url,
            cancel: () => stop.abort(),
          }),
      });
      tab.end(result.cancelled);
      if (!result.needsClient) return said("google", result);
      onGoogleSetup();
      return withLink(result.text, "Full setup guide");
    });
  };

  /**
   * GitHub's own page, which comes back to Enzo (ADR 0127). Where it can't, a code and a link: the
   * user chooses which browser opens it.
   */
  const gitHub = () => {
    const known = latest.current?.find((r) => r.provider === "github");
    const oneClick = onThisComputer() && (!known || known.one_click === true);
    const tab = signInTab(oneClick);
    setNotice({ text: "Starting GitHub sign-in…" });
    void run("github", () => approveAtGitHub(tab, !oneClick));
  };

  const approveAtGitHub = async (
    tab: ReturnType<typeof signInTab>,
    code: boolean,
  ): Promise<Notice> => {
    const stop = new AbortController();
    let useCode = false;
    let page = false;
    const result = await signInWithGitHub(client, {
      signal: stop.signal,
      code,
      ...(code
        ? {}
        : {
            // A code after all: the user opens GitHub, once it is copied.
            open: (url: string) => (page ? tab.open(url) : undefined),
          }),
      waiting: ({ url, user_code, verification_url }) => {
        page = Boolean(url);
        if (!page) tab.end();
        setNotice(
          url
            ? {
                text: "Finish signing in with GitHub in the new tab.",
                link: { href: url, label: "Open the sign-in page" },
                cancel: () => stop.abort(),
                useCode: () => {
                  useCode = true;
                  stop.abort();
                },
              }
            : {
                text: "Copy this code, open GitHub, and paste it there:",
                code: user_code,
                link: { href: verification_url, label: "Open GitHub" },
                cancel: () => stop.abort(),
              },
        );
      },
      choosing: (text, url) =>
        setNotice({
          text,
          link: { href: url, label: "Choose repositories" },
          cancel: () => stop.abort(),
          cancelLabel: "Not now",
        }),
    });
    // Once it is on GitHub's page the browser won't let Enzo close it; approving there does nothing.
    tab.end();
    if (useCode && result.cancelled) return approveAtGitHub(signInTab(false), true);
    return {
      ...said("github", result),
      ...(result.repositoriesUrl
        ? { link: { href: result.repositoriesUrl, label: "Choose repositories" } }
        : {}),
    };
  };

  return {
    rows,
    unread,
    notice,
    setNotice,
    noticeFor,
    busy,
    refresh,
    run,
    signIn: { chatgpt: chatGPT, google: () => google(), github: gitHub },
    /** Google with the user's own sign-in app, pasted. */
    signInWithOwnGoogle: google,
  };
}

/** How a sign-in goes, with what the user can do about it now. */
export function SignInNotice({ notice }: { notice: Notice | null }) {
  if (!notice) return null;
  return (
    <p className="sign-in-notice" role={notice.error ? "alert" : "status"}>
      {withoutLogin(notice.text, "any").text}
      {notice.code && (
        <>
          {" "}
          <code className="device-code">{notice.code}</code>{" "}
          <CopyButton text={notice.code} label="Copy code" />
        </>
      )}
      {notice.link && (
        <>
          {" "}
          <a href={notice.link.href} target="_blank" rel="noopener noreferrer">
            {notice.link.label}
          </a>
        </>
      )}
      {notice.googleSignInUrl && (
        <SignInLink url={notice.googleSignInUrl} label="Google sign-in link" />
      )}
      {notice.cancel && (
        <>
          {" "}
          <button type="button" onClick={notice.cancel}>
            {notice.cancelLabel ?? "Cancel"}
          </button>
        </>
      )}
      {notice.useCode && (
        <>
          {" "}
          <button type="button" className="link" onClick={notice.useCode}>
            Use a code instead
          </button>
        </>
      )}
    </p>
  );
}

/** A button that signs in where it is, and says how it goes under it. */
export function ConnectHere({
  client,
  to,
  className,
  children,
  beside,
  onChange,
  onSignedIn,
  onGoogleSetup,
}: {
  client: SignInClient;
  to: SignInTo;
  className?: string;
  /** The button's words. */
  children: ReactNode;
  /** Beside the button: another way on, or "Not now". */
  beside?: ReactNode;
  onChange?: () => void;
  onSignedIn?: (to: SignInTo, text: string) => void;
  onGoogleSetup: () => void;
}) {
  const { signIn, busy, notice } = useSignIn(client, { onChange, onSignedIn, onGoogleSetup });
  return (
    <>
      <button type="button" className={className} disabled={busy !== null} onClick={signIn[to]}>
        {children}
      </button>
      {beside}
      <SignInNotice notice={notice} />
    </>
  );
}

/** A model account in one press, the user's ChatGPT plan, with the way to the others beside it. */
export function ConnectModel({
  onOther,
  ...here
}: Pick<Parameters<typeof ConnectHere>[0], "client" | "className" | "onChange" | "onSignedIn"> & {
  /** Opens Accounts, where the other companies' keys go. */
  onOther: () => void;
}) {
  return (
    <ConnectHere
      {...here}
      to="chatgpt"
      onGoogleSetup={onOther}
      beside={
        <button type="button" className="link" onClick={onOther}>
          Use another account or an API key
        </button>
      }
    >
      Continue with ChatGPT
    </ConnectHere>
  );
}
