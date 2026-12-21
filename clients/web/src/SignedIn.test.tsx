import type { WebSession } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { lastSeen, SignedIn } from "./SignedIn.tsx";

afterEach(cleanup);

const now = new Date().toISOString();
const here: WebSession = {
  id: "a1",
  browser: "Chrome",
  os: "macOS",
  started_at: "2026-12-10T09:00:00Z",
  last_seen_at: now,
  this_browser: true,
};
const phone: WebSession = {
  id: "b2",
  browser: "Safari",
  os: "iOS",
  started_at: "2026-12-01T09:00:00Z",
  last_seen_at: "2026-12-02T09:00:00Z",
  this_browser: false,
};

function fake(list: WebSession[]) {
  let rows = [...list];
  return {
    webSessions: vi.fn(async () => rows),
    endWebSession: vi.fn(async (id: string) => {
      rows = rows.filter((r) => r.id !== id);
    }),
    endOtherWebSessions: vi.fn(async () => {
      const n = rows.filter((r) => !r.this_browser).length;
      rows = rows.filter((r) => r.this_browser);
      return n;
    }),
  };
}

describe("SignedIn", () => {
  it("lists each browser by name, and marks this one", async () => {
    render(<SignedIn client={fake([here, phone])} onSignedOut={() => {}} />);
    expect(await screen.findByText("Chrome on macOS")).toBeTruthy();
    expect(screen.getByText("Safari on iOS")).toBeTruthy();
    expect(screen.getByText("This browser")).toBeTruthy();
    expect(screen.getByText(/Active now/)).toBeTruthy();
  });

  it("asks before signing a browser out, then signs it out", async () => {
    const client = fake([here, phone]);
    render(<SignedIn client={client} onSignedOut={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out Safari on iOS" }));
    expect(client.endWebSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(client.endWebSession).toHaveBeenCalledWith("b2"));
    expect(await screen.findByText("Signed out Safari on iOS.")).toBeTruthy();
    expect(screen.queryByText("Safari on iOS")).toBeNull();
  });

  it("Keep leaves the browser signed in", async () => {
    const client = fake([here, phone]);
    render(<SignedIn client={client} onSignedOut={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out Safari on iOS" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(client.endWebSession).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Sign out Safari on iOS" })).toBeTruthy();
  });

  it("signing out this browser hands back to the app", async () => {
    const client = fake([here]);
    const onSignedOut = vi.fn();
    render(<SignedIn client={client} onSignedOut={onSignedOut} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out Chrome on macOS" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out here" }));
    await waitFor(() => expect(onSignedOut).toHaveBeenCalled());
  });

  it("signs out every other browser after asking, and hides the button when none are left", async () => {
    const client = fake([here, phone]);
    render(<SignedIn client={client} onSignedOut={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out all other browsers" }));
    expect(screen.getByText("Sign out the other browser?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Sign them out" }));
    expect(await screen.findByText("Signed out 1 other browser.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign out all other browsers" })).toBeNull();
  });

  it("says when the list can't load", async () => {
    const client = fake([]);
    client.webSessions.mockRejectedValueOnce(new Error("HTTP 500"));
    render(<SignedIn client={client} onSignedOut={() => {}} />);
    expect((await screen.findByRole("alert")).textContent).toContain("HTTP 500");
  });
});

describe("lastSeen", () => {
  const at = new Date("2026-12-18T12:00:00Z");
  it("calls the last 15 minutes now", () => {
    expect(lastSeen("2026-12-18T11:50:00Z", at)).toBe("Active now");
  });
  it("counts hours, then days", () => {
    expect(lastSeen("2026-12-18T09:00:00Z", at)).toMatch(/3 hours ago/);
    expect(lastSeen("2026-12-16T12:00:00Z", at)).toMatch(/2 days ago/);
  });
});
