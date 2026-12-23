import { useState } from "react";

/**
 * A tab opened inside the click (so it is not blocked), cut off from this page. The sign-in
 * goes there; null when the browser refused, and then the link shown beside it is the way in.
 */
export function blankTab(): Window | null {
  const tab = window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  return tab;
}

/** Send the waiting tab to the sign-in page. Throws without one: the link is shown instead. */
export function sendTo(tab: Window | null, url: string): void {
  if (!tab) throw new Error("no tab");
  tab.location.href = url;
}

/** Copies `text` and says so. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const [feedback, setFeedback] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback("Copied.");
    } catch {
      setFeedback("Could not copy. Select and copy it by hand.");
    }
  };
  return (
    <>
      <button type="button" onClick={() => void copy()}>
        {label}
      </button>
      {feedback && <span> {feedback}</span>}
    </>
  );
}

/** For when no tab opened, or it opened inside another app: the same link, to paste. */
export function SignInLink({ url, label }: { url: string; label: string }) {
  return (
    <>
      {" "}
      <input aria-label={label} type="text" value={url} readOnly />{" "}
      <CopyButton text={url} label="Copy sign-in link" />
    </>
  );
}
