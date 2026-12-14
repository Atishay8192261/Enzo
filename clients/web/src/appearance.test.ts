/// <reference types="node" />
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { apply, DEFAULT, load, remember, save, THEMES, TYPES, themeNow } from "./appearance.ts";

/** A theme's tokens as themes.css sets them (its own block, then its tone's shared one). */
function tokens(id: string): Record<string, string> {
  const found: Record<string, string> = {};
  for (const block of CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = (block[1] ?? "").split(",").map((s) => s.trim());
    if (!selectors.includes(`[data-theme="${id}"]`)) continue;
    for (const m of (block[2] ?? "").matchAll(/--([\w-]+):\s*([^;]+);/g)) {
      found[m[1] ?? ""] = (m[2] ?? "").trim();
    }
  }
  return found;
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16) / 255);
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(r ?? 0) + 0.7152 * lin(g ?? 0) + 0.0722 * lin(b ?? 0);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05);
}

// Read as text: the test runner hands CSS imports over empty (even with ?raw).
const CSS = readFileSync(`${process.cwd()}/src/themes.css`, "utf8");

describe("themes", () => {
  it.each(THEMES.map((t) => [t.id]))("%s is readable: text, quiet text, links, buttons", (id) => {
    const t = tokens(id);
    for (const name of [
      "bg",
      "surface",
      "surface-2",
      "fg",
      "muted",
      "accent",
      "accent-2",
      "accent-fg",
    ]) {
      expect(t[name], `${id} --${name}`).toMatch(/^#[0-9a-f]{6}$/);
    }
    const pairs: [string, string][] = [
      ["fg", "bg"],
      ["fg", "surface-2"],
      ["muted", "bg"],
      ["muted", "surface"],
      ["accent", "bg"], // links
      ["accent", "surface"],
      ["accent-2", "bg"], // the far end of a headline's gradient
      ["accent-fg", "accent"], // a primary button's words, on its gradient's two ends
      ["accent-fg", "accent-2"],
      ["fg", "accent-soft"], // what the user wrote
      ["error", "bg"], // a message that could not be sent
      ["on-error", "error"], // the voice note's timer
      // The page's three glows, taken at full strength (they fade into --bg): words over them.
      ["fg", "blob-1"],
      ["fg", "blob-2"],
      ["fg", "blob-3"],
      ["muted", "blob-1"],
      ["muted", "blob-2"],
      ["muted", "blob-3"],
    ];
    for (const [front, back] of pairs) {
      const ratio = contrast(t[front] ?? "", t[back] ?? "");
      expect(
        ratio,
        `${id}: --${front} on --${back} is ${ratio.toFixed(2)}:1`,
      ).toBeGreaterThanOrEqual(4.5);
    }
    // Light and dark themes say so to the browser (its scrollbars, form controls).
    const tone = THEMES.find((x) => x.id === id)?.tone;
    expect(tokens(id).warn, id).toBeDefined();
    expect(CSS).toMatch(new RegExp(`\\[data-theme="${id}"\\][^{]*\\{\\s*color-scheme: ${tone}`));
  });

  it("leaves dark and light to the chosen theme, never to the system's setting", () => {
    const app = readFileSync(`${process.cwd()}/src/App.css`, "utf8");
    expect(app).not.toMatch(/prefers-color-scheme/);
  });

  it("every typeface set has its faces", () => {
    for (const t of TYPES) {
      const block = CSS.match(new RegExp(`\\[data-type="${t.id}"\\] \\{([^}]*)\\}`))?.[1] ?? "";
      for (const name of ["--font:", "--font-display:", "--mono:", "--radius:"]) {
        expect(block, `${t.id} ${name}`).toContain(name);
      }
    }
  });
});

describe("which theme shows", () => {
  it("follows the computer, or the clock", () => {
    expect(themeNow("system", 12, false)).toBe("wobble");
    expect(themeNow("system", 12, true)).toBe("galaxy");
    expect([5, 6, 16, 17, 21, 22].map((h) => themeNow("day", h, true))).toEqual([
      "galaxy",
      "wobble",
      "wobble",
      "grape",
      "grape",
      "galaxy",
    ]);
    expect(themeNow("mint", 3, true)).toBe("mint"); // a chosen one stays
    expect(themeNow("paper", 3, true)).toBe("wobble"); // never an unknown (or retired) one
  });

  it("puts the theme, its tone and the typefaces on the page", () => {
    const root = document.createElement("html");
    apply({ theme: "day", type: "orbit" }, root, new Date(2026, 11, 7, 19), false);
    expect([root.dataset.theme, root.dataset.type, root.style.colorScheme]).toEqual([
      "grape",
      "orbit",
      "dark",
    ]);
    apply({ theme: "peach", type: "puffy" }, root, new Date(2026, 11, 7, 23), true);
    expect([root.dataset.theme, root.style.colorScheme]).toEqual(["peach", "light"]);
    // The tone is on the page too: the brands' own buttons follow it, not the system.
    expect(root.dataset.tone).toBe("light");
  });
});

describe("kept on this device", () => {
  afterEach(() => localStorage.clear());

  it("remembers a choice and comes back to it", () => {
    save({ theme: "aurora", type: "jelly" });
    expect(load()).toEqual({ theme: "aurora", type: "jelly" });
    save({ theme: "day", type: "puffy" });
    expect(load()).toEqual({ theme: "day", type: "puffy" });
  });

  it("keeps one change at a time, so two open tabs never undo each other", () => {
    save({ theme: "system", type: "bubble" });
    // Both tabs opened on that; the first picks Mint, the second (its copy still "system")
    // then picks Orbit.
    expect(remember({ theme: "mint" })).toEqual({ theme: "mint", type: "bubble" });
    expect(remember({ type: "orbit" })).toEqual({ theme: "mint", type: "orbit" });
    expect(load()).toEqual({ theme: "mint", type: "orbit" });
  });

  it("falls back to the default for anything it does not know or cannot read", () => {
    localStorage.setItem("enzo.appearance", '{"theme":"neon","type":"comic"}');
    expect(load()).toEqual(DEFAULT);
    // A choice from the earlier look (ADR 0067 before the glass themes) is retired, not broken.
    localStorage.setItem("enzo.appearance", '{"theme":"paper","type":"editorial"}');
    expect(load()).toEqual(DEFAULT);
    localStorage.setItem("enzo.appearance", "{not json");
    expect(load()).toEqual(DEFAULT);
    const refusing = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(load(refusing)).toEqual(DEFAULT);
    expect(() => save({ theme: "onyx", type: "jelly" }, refusing)).not.toThrow();
  });
});
