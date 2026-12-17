import { describe, expect, it } from "vitest";
import { loginsWords } from "./logins.ts";

describe("the login vault in words (ADR 0093)", () => {
  it("says what to do before it exists, while locked, and lists logins by number", () => {
    expect(loginsWords({ set_up: false, unlocked: false, logins: [] })).toContain(
      "No login vault yet",
    );
    const logins = [
      { id: "a", site: "https://example.com", username: "ada" },
      { id: "b", site: "https://bank.example", username: "bob" },
    ];
    const locked = loginsWords({ set_up: true, unlocked: false, logins });
    expect(locked).toContain("locked");
    expect(locked).toContain("1. ada on https://example.com");
    expect(locked).toContain("2. bob on https://bank.example");
    expect(loginsWords({ set_up: true, unlocked: true, logins: [] })).toContain("No saved logins");
  });
});
