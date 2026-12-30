import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConnectHere, ConnectModel, type SignInClient, type SignInTo } from "./SignIn.tsx";
import { accountRow, fakeTab, signInFake } from "./signIn.testing.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function here(client: SignInClient, to: SignInTo, more: { onGoogleSetup?: () => void } = {}) {
  const onChange = vi.fn();
  const onSignedIn = vi.fn();
  render(
    <ConnectHere
      client={client}
      to={to}
      onChange={onChange}
      onSignedIn={onSignedIn}
      onGoogleSetup={more.onGoogleSetup ?? (() => {})}
    >
      Connect
    </ConnectHere>,
  );
  return { onChange, onSignedIn };
}
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("a connect button, on any screen (ADR 0130)", () => {
  it.each([
    ["chatgpt", "Signed in with ChatGPT as ada@example.com."],
    ["google", "Signed in to Google as ada@example.com."],
    ["github", "Signed in to GitHub as ada."],
  ] as const)("signs in to %s with one press and says so there", async (to, words) => {
    const { tab, open } = fakeTab();
    const client = signInFake();
    const { onChange, onSignedIn } = here(client, to);
    press("Connect");
    expect(open).toHaveBeenCalledTimes(1); // in the click itself, or the browser blocks it
    await screen.findByRole("button", { name: "Cancel" });
    expect(tab.location.href).toBe(`http://127.0.0.1:8787/auth/${to}/1`);
    expect(tab.opener).toBeNull(); // the service's page can't reach this one
    client.finish();
    await screen.findByText(words, { exact: false }, { timeout: 4000 });
    expect(onSignedIn).toHaveBeenCalledWith(to, words);
    expect(onChange).toHaveBeenCalled();
    expect(tab.close).not.toHaveBeenCalled();
  });

  it("cancels: the tab closes, nothing is connected, and it can be pressed again", async () => {
    const { tab } = fakeTab();
    const cancelGoogleSignIn = vi.fn(async () => ({ status: "failed" as const, message: null }));
    const { onSignedIn } = here({ ...signInFake(), cancelGoogleSignIn }, "google");
    press("Connect");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect((await screen.findByRole("status")).textContent).toBeDefined();
    await screen.findByText("Google sign-in cancelled.");
    expect(cancelGoogleSignIn).toHaveBeenCalledWith("g1");
    expect(tab.close).toHaveBeenCalled();
    expect(onSignedIn).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Connect" })).toHaveProperty("disabled", false),
    );
  });

  it("gives the link when the browser blocks the tab", async () => {
    vi.spyOn(window, "open").mockReturnValue(null);
    here(signInFake(), "github");
    press("Connect");
    const link = await screen.findByRole("link", { name: "Open the sign-in page" });
    expect(link.getAttribute("href")).toBe("http://127.0.0.1:8787/auth/github/1");
  });

  it("closes a tab that never got a page, and says why", async () => {
    const { tab } = fakeTab();
    const startChatGPTSignIn = vi.fn(async () => {
      throw new Error("The vault is off.");
    });
    here({ ...signInFake(), startChatGPTSignIn }, "chatgpt");
    press("Connect");
    expect((await screen.findByRole("alert")).textContent).toContain("The vault is off.");
    expect(tab.close).toHaveBeenCalled();
  });

  it("uses a code instead when the user asks", async () => {
    fakeTab();
    const client = signInFake();
    here(client, "github");
    press("Connect");
    fireEvent.click(await screen.findByRole("button", { name: "Use a code instead" }));
    await screen.findByText("ABCD-1234");
    expect(client.startGitHubSignIn.mock.calls).toEqual([[true], [false]]);
  });

  it("uses a code, with no tab, on another device than Enzo's computer", async () => {
    vi.stubGlobal("location", { ...window.location, hostname: "mac.tail1234.ts.net" });
    const { open } = fakeTab();
    const client = signInFake();
    here(client, "github");
    press("Connect");
    await screen.findByText("ABCD-1234");
    expect(open).not.toHaveBeenCalled();
    expect(client.startGitHubSignIn).toHaveBeenCalledWith(false);
  });

  it("closes the tab where GitHub needs a code after all", async () => {
    const { tab } = fakeTab();
    const started = await signInFake().startGitHubSignIn(false);
    here({ ...signInFake(), startGitHubSignIn: vi.fn(async () => started) }, "github");
    press("Connect");
    await screen.findByText("ABCD-1234");
    expect(tab.close).toHaveBeenCalled();
    expect(tab.location.href).toBe("about:blank");
  });

  it("opens the Google setup steps when this Enzo has no sign-in app", async () => {
    const { tab } = fakeTab();
    const onGoogleSetup = vi.fn();
    const startGoogleSignIn = vi.fn(async () => ({
      login_id: null,
      url: null,
      needs_client: true,
      message: "Google needs your own OAuth client first.",
    }));
    const rows = [accountRow("google", { sign_in_app: null })];
    here({ ...signInFake(rows), startGoogleSignIn }, "google", { onGoogleSetup });
    press("Connect");
    await waitFor(() => expect(onGoogleSetup).toHaveBeenCalledTimes(1));
    expect(tab.close).toHaveBeenCalled(); // it was opened in the click, before this was known
  });

  it("offers the other model accounts beside ChatGPT", () => {
    const onOther = vi.fn();
    render(<ConnectModel client={signInFake()} onOther={onOther} />);
    press("Use another account or an API key");
    expect(onOther).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Continue with ChatGPT" })).toBeDefined();
  });
});
