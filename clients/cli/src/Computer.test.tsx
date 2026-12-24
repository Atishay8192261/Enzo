import { describe, expect, it, mock } from "bun:test";
import { done, enter, fakeClient, gone, press, screen, slowly, until } from "./testing.tsx";

describe("Enzo using the computer, in the terminal (ADR 0035)", () => {
  it("shows a plain sign while it works, its steps in words, and drops it at the end", async () => {
    const send = mock(() =>
      slowly(
        20,
        { type: "computer", app: "Postbox" },
        {
          type: "tool_started",
          id: "t1",
          tool: "computer_type",
          label: "Typing into “To”",
        },
        {
          type: "tool_finished",
          id: "t1",
          tool: "computer_type",
          label: "Typing into “To”",
          status: "ok",
          latency_ms: 40,
        },
        { type: "text", text: "Filled in." },
        { type: "computer", app: null },
        done({ text: "Filled in." }),
      ),
    );
    await using s = await screen(fakeClient({ send }));
    await enter(s, "fill in Bob's address");
    const frame = await until(s, "Enzo is using your computer: Postbox");
    expect(frame).toContain("esc stops it");
    const after = await gone(s, "Enzo is using your computer");
    expect(after).toContain("Typing into “To”");
    expect(after).not.toContain("computer_type"); // never a tool name (§10.3)
  });

  it("keeps the sign while Send waits for a yes, and Esc stops it", async () => {
    const stop = mock(async () => true);
    const send = mock(() =>
      slowly(
        20,
        { type: "computer", app: "Postbox" },
        {
          type: "approval_needed",
          id: "a1",
          tool: "computer_click",
          arguments: { ref: "c5", element: "Send" },
          summary: "Click “Send” in Postbox: it sends or posts something",
          detail: "The window “Postbox” holds:\n  To: bob@example.com\n  Password: (hidden)",
          privacy: [],
        },
        done({ stop: "approval_pending", text: "Waiting" }),
      ),
    );
    const bell = mock(() => {});
    await using s = await screen(fakeClient({ send, stop }), { height: 44, bell });
    await enter(s, "send it");
    const card = await until(s, "Waiting for your approval.");
    expect(card).toContain("Click “Send” in Postbox: it sends or posts something");
    // The user watches the app: the card rings once and stands out (#87).
    expect(card).toContain("Enzo is waiting for your OK");
    expect(card).toContain("╔");
    expect(bell).toHaveBeenCalledTimes(1);
    expect(card).toContain("To: bob@example.com");
    expect(card).toContain("Enzo is using your computer: Postbox");
    await press(s, "ESCAPE");
    await until(s, "Stopped using your computer");
    expect(stop).toHaveBeenCalledWith("c1", {});
    await gone(s, "Enzo is using your computer");
  });
});
