import { expect, test } from "bun:test";
import { browserCommand } from "./browser.ts";

test("a link with cmd's special characters never goes through cmd on Windows", () => {
  const link = "https://example.com/?a=1&calc|whoami^";
  const command = browserCommand("win32", link);
  expect(command).toEqual(["rundll32", "url.dll,FileProtocolHandler", link]);
  expect(command).not.toContain("cmd");
});

test("each platform opens the link with its own program", () => {
  expect(browserCommand("darwin", "https://example.com")).toEqual(["open", "https://example.com"]);
  expect(browserCommand("linux", "/tmp/a b.pdf")).toEqual(["xdg-open", "/tmp/a b.pdf"]);
});

test("a target that reads as an option is never opened", () => {
  expect(browserCommand("linux", "--help")).toBeNull();
  expect(browserCommand("darwin", "-a Calculator")).toBeNull();
  expect(browserCommand("win32", "a\0b")).toBeNull();
});
