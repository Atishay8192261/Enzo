import { describe, expect, it } from "vitest";
import { EVERY_POPULAR, POPULAR, popular, signInEnded, tipFor } from "./popular.ts";
import { offerWords } from "./present.ts";

describe("popular services (#230 D13, ADR 0115)", () => {
  it("keeps a service hidden until what Enzo may use there is proven", () => {
    expect(EVERY_POPULAR.filter((p) => p.hidden).map((p) => p.name)).toEqual(["huggingface"]);
    expect(POPULAR.map((p) => p.name)).toEqual([
      "notion",
      "linear",
      "atlassian",
      "sentry",
      "todoist",
      "stripe",
    ]);
    expect(popular("Stripe")?.url).toBe("https://mcp.stripe.com");
    expect(popular("huggingface")).toBeUndefined();
  });

  it("suggests a Stripe sandbox first, and says the sign-in ends", () => {
    expect(tipFor("https://mcp.stripe.com")).toContain("Start with a sandbox");
    expect(tipFor("https://mcp.stripe.com")).toContain("every 14 days");
    expect(tipFor("https://mcp.linear.app/mcp")).toBeNull();
    expect(tipFor(undefined)).toBeNull();
  });

  it("knows a sign-in that ended from any other stop", () => {
    const ended = { sign_in: true, state: "failed", detail: "sign in again: /connectors check x" };
    expect(signInEnded(ended)).toBe(true);
    expect(signInEnded({ ...ended, state: "working" })).toBe(false);
    expect(signInEnded({ ...ended, sign_in: false })).toBe(false);
    expect(signInEnded({ ...ended, detail: "paused for 15 minutes" })).toBe(false);
    expect(signInEnded({ ...ended, detail: null })).toBe(false);
  });

  it("says what Enzo keeps to at a service with its tools", () => {
    const tools = [{ changes: false }];
    expect(offerWords({ label: "Stripe", tools, note: "Enzo can only read here." })).toBe(
      "Stripe offers 1 tool: 1 only reads, 0 change things. Enzo can only read here.",
    );
    expect(offerWords({ label: "Notes", tools, note: null })).toBe(
      "Notes offers 1 tool: 1 only reads, 0 change things.",
    );
  });
});
