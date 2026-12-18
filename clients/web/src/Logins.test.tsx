import type { LoginsClient } from "@enzo/chat";
import type { LoginMethod, LoginVault } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Logins } from "./Logins.tsx";

afterEach(cleanup);

// Built at run time: nothing here is a real secret.
const PHRASE = ["open", "sesame", "now"].join("-");
const ADA_WORD = ["ada", "word", "42"].join("-");
const ADA = { id: "l1", site: "https://example.com", username: "ada" };

function fake(start: LoginVault) {
  let vault = start;
  const set = (next: Partial<LoginVault>) => {
    vault = { ...vault, ...next };
    return vault;
  };
  const client = {
    logins: vi.fn(async () => vault),
    loginsSetup: vi.fn(async (_p: string) => set({ set_up: true, unlocked: true })),
    loginsUnlock: vi.fn(async (p: string) => {
      if (p !== PHRASE) throw new Error("HTTP 403: that is not the vault passphrase");
      return set({ unlocked: true });
    }),
    loginsLock: vi.fn(async () => set({ unlocked: false })),
    loginAdd: vi.fn(async (site: string, username: string, _p: string, method?: LoginMethod) => {
      const added = { id: "l2", site, username, method: method ?? "password" };
      set({ logins: [...vault.logins, added] });
      return added;
    }),
    loginDelete: vi.fn(async (id: string) =>
      set({ logins: vault.logins.filter((l) => l.id !== id) }),
    ),
  } satisfies LoginsClient;
  return client;
}

describe("the Logins panel (ADR 0093)", () => {
  it("sets up the vault with a passphrase and clears the box after sending it", async () => {
    const client = fake({ set_up: false, unlocked: false, logins: [] });
    render(<Logins client={client} />);
    const box = await screen.findByLabelText(/Choose a vault passphrase/);
    expect((box as HTMLInputElement).type).toBe("password");
    fireEvent.change(box, { target: { value: PHRASE } });
    fireEvent.click(screen.getByRole("button", { name: "Set up" }));
    await screen.findByRole("button", { name: "Lock now" });
    expect(client.loginsSetup).toHaveBeenCalledWith(PHRASE);
    expect(document.body.innerHTML).not.toContain(PHRASE);
  });

  it("lists logins while locked, unlocks, refuses a wrong passphrase, and locks again", async () => {
    const client = fake({ set_up: true, unlocked: false, logins: [ADA] });
    render(<Logins client={client} />);
    await screen.findByText(/ada on https:\/\/example.com/);
    expect(screen.queryByRole("button", { name: "Save login" })).toBeNull();
    const box = screen.getByLabelText("Vault passphrase");
    fireEvent.change(box, { target: { value: `wrong-${"w".repeat(10)}` } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock" }));
    expect((await screen.findByRole("alert")).textContent).toContain("not the vault passphrase");
    expect((screen.getByLabelText("Vault passphrase") as HTMLInputElement).value).toBe("");
    fireEvent.change(screen.getByLabelText("Vault passphrase"), { target: { value: PHRASE } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock" }));
    fireEvent.click(await screen.findByRole("button", { name: "Lock now" }));
    await screen.findByLabelText("Vault passphrase");
    expect(client.loginsLock).toHaveBeenCalledTimes(1);
  });

  it("adds a login, never shows or keeps the password, and deletes one (also while locked)", async () => {
    const client = fake({ set_up: true, unlocked: true, logins: [ADA] });
    render(<Logins client={client} />);
    await screen.findByRole("button", { name: "Lock now" });
    fireEvent.change(screen.getByLabelText("Site"), { target: { value: "https://bank.example" } });
    fireEvent.change(screen.getByLabelText("Username or email"), { target: { value: "bob" } });
    const pw = screen.getByLabelText("Password", { selector: "input[type=password]" });
    expect((pw as HTMLInputElement).type).toBe("password");
    fireEvent.change(pw, { target: { value: ADA_WORD } });
    fireEvent.click(screen.getByRole("button", { name: "Save login" }));
    await screen.findByText(/bob on https:\/\/bank.example/);
    expect(client.loginAdd).toHaveBeenCalledWith(
      "https://bank.example",
      "bob",
      ADA_WORD,
      "password",
    );
    expect(
      (screen.getByLabelText("Password", { selector: "input[type=password]" }) as HTMLInputElement)
        .value,
    ).toBe("");
    expect(document.body.innerHTML).not.toContain(ADA_WORD);

    fireEvent.click(screen.getByRole("button", { name: "Lock now" }));
    await screen.findByLabelText("Vault passphrase");
    const list = screen.getByRole("list", { name: "Saved logins" });
    fireEvent.click(
      within(list).getByRole("button", { name: "Delete ada on https://example.com" }),
    );
    await waitFor(() => expect(screen.queryByText(/ada on https/)).toBeNull());
    expect(client.loginDelete).toHaveBeenCalledWith("l1");
  });

  it("saves a Google, Microsoft or emailed-code login with no password (Hark gap 11)", async () => {
    const client = fake({ set_up: true, unlocked: true, logins: [] });
    render(<Logins client={client} />);
    await screen.findByRole("button", { name: "Lock now" });
    fireEvent.click(screen.getByRole("radio", { name: "Google" }));
    expect(screen.queryByLabelText("Password", { selector: "input[type=password]" })).toBeNull();
    expect(screen.getByText(/Sign in with Google/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Site"), { target: { value: "https://figma.com" } });
    fireEvent.change(screen.getByLabelText("Google account email"), {
      target: { value: "ada@gmail.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save login" }));
    await screen.findByText(/ada@gmail.com on https:\/\/figma.com \(Google\)/);
    expect(client.loginAdd).toHaveBeenCalledWith(
      "https://figma.com",
      "ada@gmail.com",
      "",
      "google",
    );
  });

  it("drops a typed password when another way to sign in is picked", async () => {
    const client = fake({ set_up: true, unlocked: true, logins: [] });
    render(<Logins client={client} />);
    await screen.findByRole("button", { name: "Lock now" });
    fireEvent.change(screen.getByLabelText("Password", { selector: "input[type=password]" }), {
      target: { value: ADA_WORD },
    });
    fireEvent.click(screen.getByRole("radio", { name: "Emailed code" }));
    fireEvent.click(screen.getByRole("radio", { name: "Password" }));
    expect(
      (screen.getByLabelText("Password", { selector: "input[type=password]" }) as HTMLInputElement)
        .value,
    ).toBe("");
  });

  it("shows why the gateway refused, and the password is cleared even then", async () => {
    const client = fake({ set_up: true, unlocked: true, logins: [] });
    client.loginAdd.mockRejectedValueOnce(new Error("HTTP 423: the login vault is locked"));
    render(<Logins client={client} />);
    await screen.findByRole("button", { name: "Lock now" });
    fireEvent.change(screen.getByLabelText("Site"), { target: { value: "https://a.example" } });
    fireEvent.change(screen.getByLabelText("Username or email"), { target: { value: "ada" } });
    fireEvent.change(screen.getByLabelText("Password", { selector: "input[type=password]" }), {
      target: { value: ADA_WORD },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save login" }));
    expect((await screen.findByRole("alert")).textContent).toContain("locked");
    expect(
      (screen.getByLabelText("Password", { selector: "input[type=password]" }) as HTMLInputElement)
        .value,
    ).toBe("");
  });
});
