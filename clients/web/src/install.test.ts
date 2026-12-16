import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { registerInstall } from "./install.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("the installable web app (ADR 0083)", () => {
  it("has a manifest a phone can install from", () => {
    const manifest = JSON.parse(read("../public/manifest.webmanifest"));
    expect(manifest).toMatchObject({
      name: "Enzo",
      short_name: "Enzo",
      start_url: "/",
      scope: "/",
      display: "standalone",
    });
    const sizes = manifest.icons.map((i: { sizes: string }) => i.sizes);
    expect(sizes).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    const page = read("../index.html");
    expect(page).toContain('<link rel="manifest" href="/manifest.webmanifest" />');
    expect(page).toContain('<link rel="apple-touch-icon" href="/apple-touch-icon.png" />');
  });

  it("has a service worker that keeps nothing and handles no request", () => {
    const code = read("../public/sw.js")
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .join("\n");
    expect(code).not.toMatch(/caches|fetch|indexedDB|localStorage|cache\.put/);
    expect(code).toContain('addEventListener("install"');
    expect(code).not.toContain('addEventListener("fetch"');
  });

  it("registers the worker only where a browser allows one", async () => {
    const register = vi.fn(async () => ({}) as ServiceWorkerRegistration);
    const nav = { serviceWorker: { register } } as unknown as Navigator;
    expect(await registerInstall(nav, false)).toBe(false); // plain http to another computer
    expect(register).not.toHaveBeenCalled();
    expect(await registerInstall(nav, true)).toBe(true);
    expect(register).toHaveBeenCalledWith("/sw.js", { scope: "/" });
    const failing = {
      serviceWorker: { register: vi.fn(async () => Promise.reject(new Error("no"))) },
    } as unknown as Navigator;
    expect(await registerInstall(failing, true)).toBe(false);
    expect(await registerInstall({} as Navigator, true)).toBe(false);
  });
});
