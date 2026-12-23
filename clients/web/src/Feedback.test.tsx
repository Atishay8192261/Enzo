import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { FEEDBACK_REPO, Feedback, feedbackUrl } from "./Feedback.tsx";

afterEach(cleanup);

describe("Send feedback", () => {
  it("opens a prefilled GitHub issue for the user to post, and posts nothing itself", () => {
    render(<Feedback version="0.4.1" />);
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    const form = screen.getByRole("region", { name: "Send feedback" });
    // Nothing to open until they say something.
    expect(screen.getByRole("button", { name: "Open on GitHub" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Bug" }).getAttribute("aria-pressed")).toBe("true");

    fireEvent.change(screen.getByRole("textbox", { name: "Feedback" }), {
      target: { value: "Search froze\nafter typing a long word" },
    });
    const link = screen.getByRole("link", { name: "Open on GitHub" }) as HTMLAnchorElement;
    expect(link.target).toBe("_blank");
    expect(link.rel).toContain("noopener");
    const url = new URL(link.href);
    expect(`${url.origin}${url.pathname}`).toBe(`${FEEDBACK_REPO}/issues/new`);
    expect(url.searchParams.get("title")).toBe("Bug: Search froze");
    // No label: the link works whether or not the repo has one (it has no "feedback" label).
    expect(url.searchParams.has("labels")).toBe(false);
    expect(url.searchParams.get("body")).toContain("after typing a long word");
    expect(url.searchParams.get("body")).toContain("Enzo 0.4.1");

    fireEvent.click(screen.getByRole("button", { name: "Other" }));
    const other = new URL(
      (screen.getByRole("link", { name: "Open on GitHub" }) as HTMLAnchorElement).href,
    );
    expect(other.searchParams.get("title")).toBe("Feedback: Search froze");
    expect(other.searchParams.has("labels")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(form.isConnected).toBe(false);
    expect(screen.getByRole("button", { name: "Send feedback" })).toBeTruthy();
  });

  it("keeps a very long report under GitHub's address limit", () => {
    const url = feedbackUrl("bug", "x".repeat(20000), null);
    expect(feedbackUrl("bug", "é🙂".repeat(5000), null).length).toBeLessThan(8000);
    expect(url.length).toBeLessThan(8000);
    expect(new URL(url).searchParams.get("body")).toContain("version unknown");
  });
});
