import { describe, expect, it } from "vitest";
import { loginLine, loginsWords } from "./logins.ts";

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

  it("says how a login signs in when it isn't a password (Hark gap 11)", () => {
    const at = { id: "a", site: "https://figma.com", username: "ada@gmail.com" };
    expect(loginLine(at)).toBe("ada@gmail.com on https://figma.com");
    expect(loginLine({ ...at, method: "password" })).toBe("ada@gmail.com on https://figma.com");
    expect(loginLine({ ...at, method: "google" })).toBe(
      "ada@gmail.com on https://figma.com (Google)",
    );
    expect(loginLine({ ...at, method: "email_code" })).toBe(
      "ada@gmail.com on https://figma.com (Emailed code)",
    );
  });
});
