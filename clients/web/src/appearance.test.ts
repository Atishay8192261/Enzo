import { afterEach, describe, expect, it } from "vitest";
import { apply, DEFAULT, load, save, skyAt, skyFor } from "./appearance.ts";

describe("the sky", () => {
  it("changes look at 5, 8, 17 and 20 o'clock", () => {
    expect([4, 5, 7, 8, 16, 17, 19, 20, 23, 0].map(skyAt)).toEqual([
      "night",
      "dawn",
      "dawn",
      "day",
      "day",
      "sunset",
      "sunset",
      "night",
      "night",
      "night",
    ]);
  });

  it("is pinned by Light (Day) and Dark (Night), and follows the hour on Auto", () => {
    expect([
      skyFor("light", 2),
      skyFor("dark", 12),
      skyFor("auto", 12),
      skyFor("auto", 21),
    ]).toEqual(["day", "night", "day", "night"]);
  });
});

describe("which theme shows", () => {
  it("puts the theme and the browser's colour scheme on the page", () => {
    const root = document.createElement("html");
    const at = (hour: number) => new Date(2026, 11, 7, hour);
    apply("auto", root, at(19)); // sunset: still light
    expect([root.dataset.theme, root.style.colorScheme]).toEqual(["light", "light"]);
    apply("auto", root, at(21));
    expect([root.dataset.theme, root.style.colorScheme]).toEqual(["dark", "dark"]);
    apply("light", root, at(23));
    expect(root.dataset.theme).toBe("light");
    apply("dark", root, at(12));
    expect(root.dataset.theme).toBe("dark");
  });
});

describe("kept on this device", () => {
  afterEach(() => localStorage.clear());

  it("remembers a choice and comes back to it", () => {
    save("dark");
    expect(load()).toBe("dark");
    save("light");
    expect(load()).toBe("light");
  });

  it("turns anything older or unreadable into Auto", () => {
    for (const old of [
      '{"theme":"mint","type":"orbit"}',
      '{"theme":"system","type":"editorial"}',
      '{"theme":"day"}',
      '{"mode":"neon"}',
      "null",
      "{not json",
    ]) {
      localStorage.setItem("enzo.appearance", old);
      expect(load(), old).toBe(DEFAULT);
    }
    expect(DEFAULT).toBe("auto");
    const refusing = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(load(refusing)).toBe("auto");
    expect(() => save("dark", refusing)).not.toThrow();
  });
});
