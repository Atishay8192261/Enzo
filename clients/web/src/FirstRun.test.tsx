import { readFileSync } from "node:fs";
import { GatewayError } from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FIRST_ASKS, FirstRun, type FirstRunClient, SignedOut } from "./FirstRun.tsx";
import { accountRow, fakeTab, signInFake } from "./signIn.testing.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const setupDone = { done: true, finished_at: "2026-12-18T00:00:00Z", mac: false };

function fake(over: Partial<FirstRunClient> = {}): FirstRunClient {
  return {
    finishSetup: vi.fn(async () => setupDone),
    callMe: vi.fn(async (name: string) => ({
      id: 1,
      text: `Goes by ${name}.`,
      kind: "about" as const,
      about: "name",
      said_by: "user" as const,
      happened_on: null,
      learned_at: "2026-12-18T00:00:00Z",
      chat: null,
      conversation_id: null,
      source: "you said",
      quiet: false,
    })),
    ...signInFake(),
    startChatGPTSignIn: vi.fn(async () => ({ login_id: "l1", url: "https://auth.example/x" })),
    chatGPTSignIn: vi.fn(async () => ({ status: "connected" as const, first_time: false })),
    ...over,
  } as FirstRunClient;
}

function run(client = fake(), modelReady = true) {
  const onSettings = vi.fn();
  const onGoogleSetup = vi.fn();
  const onAccounts = vi.fn();
  const onAsk = vi.fn();
  const onDone = vi.fn();
  render(
    <FirstRun
      client={client}
      modelReady={modelReady}
      onSettings={onSettings}
      onGoogleSetup={onGoogleSetup}
      onAccounts={onAccounts}
      onAsk={onAsk}
      onDone={onDone}
    />,
  );
  return { client, onSettings, onGoogleSetup, onAccounts, onAsk, onDone };
}

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("FirstRun", () => {
  it("walks from hello to a first ask, keeping the name in memory", async () => {
    const { client, onAsk } = run();
    expect(screen.getByRole("heading", { name: "Enzo" })).toBeDefined();
    expect(screen.getByRole("list", { name: "Step 1 of 5" })).toBeDefined();
    press("Wake Enzo up");
    fireEvent.change(screen.getByRole("textbox", { name: "Your name" }), {
      target: { value: "  Atie " },
    });
    press("Next");
    await screen.findByRole("heading", { name: "Give Enzo a brain" });
    expect(client.callMe).toHaveBeenCalledWith("Atie");
    expect(screen.getByRole("status").textContent).toContain("A model account is connected.");
    press("Next");
    expect(screen.getByRole("heading", { name: "Make Enzo yours" })).toBeDefined();
    press("Next");
    expect(screen.getByRole("heading", { name: "Hi Atie. I'm awake." })).toBeDefined();
    press(FIRST_ASKS[0]);
    expect(client.finishSetup).toHaveBeenCalled();
    expect(onAsk).toHaveBeenCalledWith(FIRST_ASKS[0]);
  });

  it("cancels a ChatGPT sign-in that waits, and offers it again", async () => {
    const tab = { opener: null, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const cancelChatGPTSignIn = vi.fn(async () => ({ status: "failed", message: null }));
    run(
      fake({
        chatGPTSignIn: vi.fn(async () => ({ status: "pending", message: null })),
        cancelChatGPTSignIn,
      } as unknown as Partial<FirstRunClient>),
      false,
    );
    press("Wake Enzo up");
    press("Skip");
    press("Continue with ChatGPT");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await screen.findByText("ChatGPT sign-in cancelled.");
    expect(cancelChatGPTSignIn).toHaveBeenCalledExactlyOnceWith("l1");
    expect(tab.close).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Continue with ChatGPT" })).toHaveProperty(
      "disabled",
      false,
    );
    open.mockRestore();
  });

  it("skips the name when none is typed, and says why a name was refused", async () => {
    const callMe = vi.fn(async () => {
      throw new GatewayError("PUT /memory/name failed: HTTP 422: That name can't be used", 422);
    });
    const { client } = run(fake({ callMe }));
    press("Wake Enzo up");
    fireEvent.change(screen.getByRole("textbox", { name: "Your name" }), {
      target: { value: "<b>" },
    });
    press("Next");
    expect((await screen.findByRole("alert")).textContent).toBe("That name can't be used");
    fireEvent.change(screen.getByRole("textbox", { name: "Your name" }), {
      target: { value: "" },
    });
    press("Skip");
    expect(screen.getByRole("heading", { name: "Give Enzo a brain" })).toBeDefined();
    expect(client.callMe).toHaveBeenCalledTimes(1);
  });

  it("signs in with ChatGPT on the brain step, or opens Accounts for another account", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue({ location: {} } as Window);
    const { client, onSettings } = run(fake(), false);
    press("Wake Enzo up");
    press("Skip");
    press("Use another account or an API key");
    expect(onSettings).toHaveBeenCalledWith("Accounts");
    press("Continue with ChatGPT");
    expect(open).toHaveBeenCalled();
    await screen.findByRole("heading", { name: "Make Enzo yours" }, { timeout: 3000 });
    expect(client.chatGPTSignIn).toHaveBeenCalledWith("l1");
    open.mockRestore();
  });

  const toYours = () => {
    press("Wake Enzo up");
    press("Skip");
    press("Next");
  };

  it.each([
    ["Google", "google", "Signed in to Google as ada@example.com."],
    ["GitHub", "github", "Signed in to GitHub as ada."],
  ])("connects %s with one press, right there (ADR 0130)", async (name, service, words) => {
    const { tab, open } = fakeTab();
    const signIn = signInFake();
    const { onSettings, onAccounts } = run(fake(signIn));
    toYours();
    press(new RegExp(name));
    await screen.findByText(new RegExp(`Finish signing in with ${name} in the new tab`));
    expect(open).toHaveBeenCalledTimes(1);
    expect(tab.location.href).toBe(`http://127.0.0.1:8787/auth/${service}/1`);
    signIn.finish();
    await screen.findByText(words, undefined, { timeout: 4000 });
    // Still on the same step, which now says so, with nothing more to press for it.
    expect(screen.getByRole("heading", { name: "Make Enzo yours" })).toBeDefined();
    await screen.findByText("Connected");
    expect(screen.queryByRole("button", { name: new RegExp(name) })).toBeNull();
    expect(onSettings).not.toHaveBeenCalled();
    expect(onAccounts).toHaveBeenCalled();
  });

  it("opens the steps for a Google sign-in app only where Enzo has none", async () => {
    const { open } = fakeTab();
    const startGoogleSignIn = vi.fn(async () => ({
      login_id: null,
      url: null,
      needs_client: true,
      message: "Google needs your own OAuth client first.",
    }));
    const rows = [accountRow("google", { sign_in_app: null }), accountRow("github")];
    const { onGoogleSetup } = run(fake({ ...signInFake(rows), startGoogleSignIn }));
    toYours();
    await waitFor(() => expect(screen.getByRole("button", { name: /Google/ })).toBeDefined());
    await act(async () => {});
    press(/Google/);
    await waitFor(() => expect(onGoogleSetup).toHaveBeenCalledTimes(1));
    expect(open).not.toHaveBeenCalled(); // no empty tab
  });

  it("opens Settings for phone pings, which need a choice there", () => {
    const { onSettings } = run();
    toYours();
    press(/Phone pings/);
    expect(onSettings.mock.calls).toEqual([["Phone"]]);
  });

  it("has no asks to try without a model, and Go to Home finishes setup", () => {
    const { client, onDone } = run(fake(), false);
    press("Wake Enzo up");
    press("Skip");
    press("Later");
    press("Next");
    expect(screen.getByText("Connect a model account and I can start helping.")).toBeDefined();
    expect(screen.getByRole("button", { name: "Continue with ChatGPT" })).toBeDefined(); // right here
    expect(screen.queryByRole("button", { name: FIRST_ASKS[0] })).toBeNull();
    press("Go to Home");
    expect(client.finishSetup).toHaveBeenCalled();
    expect(onDone).toHaveBeenCalled();
  });

  it("can be skipped from any step, and goes back a step", () => {
    const { client, onDone } = run();
    press("Wake Enzo up");
    press("Back");
    expect(screen.getByRole("button", { name: "Wake Enzo up" })).toBeDefined();
    press("Skip setup");
    expect(client.finishSetup).toHaveBeenCalled();
    expect(onDone).toHaveBeenCalled();
  });
});

describe("SignedOut", () => {
  it("gives the one command that signs this browser in", async () => {
    render(<SignedOut />);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("enzo web"));
  });
});

describe("steps flow into each other", () => {
  const motion = (reduce: boolean) =>
    vi.stubGlobal(
      "matchMedia",
      vi.fn((query: string) => ({ matches: reduce && query.includes("reduce"), media: query })),
    );
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("keeps the step being left a moment, sliding away, hidden and inert", () => {
    vi.useFakeTimers();
    motion(false);
    run();
    fireEvent.click(screen.getByRole("button", { name: "Wake Enzo up" }));
    const leaving = document.querySelector(".fr-leaving");
    expect(leaving?.getAttribute("data-step-name")).toBe("hello");
    expect(leaving?.getAttribute("aria-hidden")).toBe("true");
    expect(leaving?.hasAttribute("inert")).toBe(true);
    expect(screen.getByRole("heading", { name: "What should I call you?" })).toBeDefined();
    act(() => vi.advanceTimersByTime(400));
    expect(document.querySelector(".fr-leaving")).toBeNull();
  });

  it("slides away the very node that showed, so what was moving carries on", () => {
    vi.useFakeTimers();
    motion(false);
    run();
    const hello = document.querySelector('main[data-step-name="hello"]');
    fireEvent.click(screen.getByRole("button", { name: "Wake Enzo up" }));
    expect(document.querySelector(".fr-leaving")).toBe(hello);
  });

  it("keeps Back in place on hello, hidden and out of reach, so it fades in", () => {
    motion(false);
    run();
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull();
    const back = document.querySelector(".fr-back");
    expect(back?.getAttribute("aria-hidden")).toBe("true");
    expect(back?.hasAttribute("inert")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Wake Enzo up" }));
    expect(screen.getByRole("button", { name: "Back" })).toBeDefined();
  });

  it("goes back the other way", () => {
    vi.useFakeTimers();
    motion(false);
    run();
    fireEvent.click(screen.getByRole("button", { name: "Wake Enzo up" }));
    act(() => vi.advanceTimersByTime(400));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(document.querySelector(".fr-leaving")?.getAttribute("data-leave")).toBe("back");
  });

  it("with reduced motion, each step simply replaces the last", () => {
    motion(true);
    run();
    fireEvent.click(screen.getByRole("button", { name: "Wake Enzo up" }));
    expect(document.querySelector(".fr-leaving")).toBeNull();
  });
});

describe("no double image between steps", () => {
  it("has the old step gone before any of the next one shows", () => {
    const css = readFileSync(`${process.cwd()}/src/firstrun.css`, "utf8");
    const seconds = (rule: string, re: RegExp) => {
      const at = css.indexOf(`${rule} {`);
      expect(at, rule).toBeGreaterThanOrEqual(0);
      const m = css.slice(at, css.indexOf("}", at)).match(re);
      expect(m, rule).not.toBeNull();
      return Number(m?.[1]);
    };
    const gone = seconds(".fr-leaving", /fr-leave ([\d.]+)s/);
    const shows = seconds(
      ".fr-page[data-moved]:not(.fr-leaving)",
      /fr-appear [\d.]+s var\(--ease\) ([\d.]+)s/,
    );
    const firstWords = seconds(".fr-in", /fr-up [\d.]+s var\(--ease\) ([\d.]+)s/);
    expect(gone).toBeLessThan(shows);
    expect(shows).toBeLessThanOrEqual(firstWords);
  });
});
