import type { Connector, ProviderConnection } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Connectors, firstTab } from "./Connectors.tsx";
import { accountRow, fakeTab, signInFake } from "./signIn.testing.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

type Client = Parameters<typeof Connectors>[0]["client"] & ReturnType<typeof signInFake>;

const account = (provider: string, connected: boolean, label: string | null = null) =>
  accountRow(provider, { connected, label });
const linear = {
  name: "linear",
  label: "Linear",
  transport: "http",
  where: "https://mcp.linear.app/mcp",
  has_key: false,
  sign_in: true,
  state: "working",
  detail: null,
  tools: [],
} as Connector;

function client(connectors: Connector[], accounts: ProviderConnection[]): Client {
  return {
    connectors: vi.fn(async () => connectors),
    ...signInFake(accounts),
  } as unknown as Client;
}

describe("Connections tabs (ADR 0109)", () => {
  it("opens on Connected when anything is connected, else on Suggested", () => {
    expect(firstTab([], [])).toBe("suggested");
    expect(firstTab([], [account("openai", true)])).toBe("suggested"); // a model, not a service
    expect(firstTab([], [account("google", true)])).toBe("connected");
    expect(firstTab([linear], [])).toBe("connected");
  });

  it("shows a connected Google under Connected, and GitHub to connect under Suggested", async () => {
    const onOpenAccounts = vi.fn();
    render(
      <Connectors
        client={client([], [account("google", true, "atie@example.com"), account("github", false)])}
        onOpenAccounts={onOpenAccounts}
      />,
    );
    const connected = await screen.findByRole("list", { name: "Connected accounts" });
    expect(within(connected).getByText("Google")).toBeTruthy();
    expect(within(connected).getByText("atie@example.com")).toBeTruthy();
    expect(within(connected).queryByText("GitHub")).toBeNull();
    fireEvent.click(within(connected).getByRole("button", { name: "Manage Google in Accounts" }));
    expect(onOpenAccounts).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Suggested" }));
    const toAdd = screen.getByRole("list", { name: "Accounts" });
    expect(within(toAdd).queryByText("Google")).toBeNull();
    expect(within(toAdd).getByRole("button", { name: "Connect GitHub" })).toBeTruthy();
    expect(screen.getByRole("list", { name: "Popular connectors" })).toBeTruthy();
    expect(screen.getByLabelText("Connector name")).toBeTruthy();
  });

  it("connects GitHub with one press, and shows it under Connected (ADR 0130)", async () => {
    const { tab } = fakeTab();
    const c = client([], [account("google", false), account("github", false)]);
    const onOpenAccounts = vi.fn();
    const onAccounts = vi.fn();
    render(<Connectors client={c} onOpenAccounts={onOpenAccounts} onAccounts={onAccounts} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect GitHub" }));
    await screen.findByText("Finish signing in with GitHub in the new tab.");
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/github/1");
    c.finish();
    const connected = await screen.findByRole(
      "list",
      { name: "Connected accounts" },
      { timeout: 4000 },
    );
    expect(within(connected).getByText("GitHub")).toBeTruthy();
    expect(screen.getByText("Signed in to GitHub as ada.")).toBeTruthy();
    expect(onOpenAccounts).not.toHaveBeenCalled();
    expect(onAccounts).toHaveBeenCalled();
  });

  it("says when nothing is connected, and points to the suggestions", async () => {
    render(<Connectors client={client([], [])} onOpenAccounts={vi.fn()} />);
    // Nothing connected: it opens on Suggested.
    expect(await screen.findByRole("list", { name: "Popular connectors" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Connected" }));
    expect(screen.getByText(/Nothing is connected yet/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "See suggestions" }));
    expect(screen.getByRole("button", { name: "Suggested" }).getAttribute("aria-pressed")).toBe(
      "true",
    );
  });

  it("leaves the account rows out where Accounts can't be opened", async () => {
    render(<Connectors client={client([linear], [account("google", true)])} />);
    expect(await screen.findByText("Linear")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Connected accounts" })).toBeNull();
  });

  it("reads the accounts once, though the Accounts callback changes on every render", async () => {
    const c = client([], [account("google", true)]);
    const { rerender } = render(<Connectors client={c as never} onOpenAccounts={() => {}} />);
    await screen.findByRole("list", { name: "Connected accounts" });
    rerender(<Connectors client={c as never} onOpenAccounts={() => {}} />);
    rerender(<Connectors client={c as never} onOpenAccounts={() => {}} />);
    expect(c.connections).toHaveBeenCalledTimes(1);
  });
  it("closes the tab when the service names no sign-in page, and says why", async () => {
    const tab = { opener: null, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const startConnectorSignIn = vi.fn(async () => {
      throw new Error("Notion did not name a sign-in page within 20 seconds");
    });
    render(
      <Connectors client={{ ...(client([], []) as object), startConnectorSignIn } as never} />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Connect Notion" }));
    expect((await screen.findByRole("alert")).textContent).toContain("did not name a sign-in page");
    expect(tab.close).toHaveBeenCalledTimes(1);
    open.mockRestore();
  });

  it("shows the link to paste when the browser opened no tab", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const signIn = {
      startConnectorSignIn: vi.fn(async () => ({ login_id: "l1", url: "http://x/auth" })),
      connectorSignIn: vi.fn(async () => ({ status: "pending", message: null, preview: null })),
    };
    render(<Connectors client={{ ...(client([], []) as object), ...signIn } as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Notion" }));
    expect(await screen.findByLabelText("Connector sign-in link")).toHaveProperty(
      "value",
      "http://x/auth",
    );
    open.mockRestore();
  });

  it("cancels while the sign-in waits, and leaves nothing behind", async () => {
    const tab = { opener: null, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const signIn = {
      startConnectorSignIn: vi.fn(async () => ({ login_id: "l1", url: "http://x/auth" })),
      connectorSignIn: vi.fn(async () => ({ status: "pending", message: null, preview: null })),
      cancelConnectorSignIn: vi.fn(async () => ({
        status: "failed",
        message: null,
        preview: null,
      })),
    };
    render(<Connectors client={{ ...(client([], []) as object), ...signIn } as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Notion" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await screen.findByText("Sign-in cancelled. Nothing was added.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(signIn.cancelConnectorSignIn).toHaveBeenCalledExactlyOnceWith("l1");
    expect(tab.close).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Connect Notion" })).toHaveProperty(
      "disabled",
      false,
    );
    expect(screen.getByLabelText("Connector name")).toHaveProperty("value", "");
    open.mockRestore();
  });

  it("forgets a finished sign-in that is not added, and says what removing leaves", async () => {
    const tab = { opener: null, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const signIn = {
      startConnectorSignIn: vi.fn(async () => ({ login_id: "l1", url: "http://x/auth" })),
      connectorSignIn: vi.fn(async () => ({
        status: "connected",
        message: null,
        preview: { name: "notion", label: "Notion", tools: [] },
      })),
      cancelConnectorSignIn: vi.fn(async () => ({})),
      removeConnector: vi.fn(async () => {}),
    };
    render(<Connectors client={{ ...(client([linear], []) as object), ...signIn } as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "Suggested" }));
    fireEvent.click(await screen.findByRole("button", { name: "Connect Notion" }));
    const preview = await screen.findByRole("region", { name: "New connector" });
    fireEvent.click(within(preview).getByRole("button", { name: "Cancel" }));
    await screen.findByText("Not added. Nothing was saved.");
    expect(signIn.cancelConnectorSignIn).toHaveBeenCalledExactlyOnceWith("l1");

    fireEvent.click(screen.getByRole("button", { name: "Connected" }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove Linear" }));
    const ask = screen.getByRole("group", { name: "Remove Linear?" });
    expect(ask.textContent).toContain("Remove it and sign out?");
    fireEvent.click(within(ask).getByRole("button", { name: "Remove" }));
    expect((await screen.findByRole("status")).textContent).toBe(
      "Removed Linear and its sign-in from this computer. To end Enzo's access there too, remove Enzo in Linear's own settings.",
    );
    open.mockRestore();
  });

  it("names each server by its label, and says why one stopped or failed", async () => {
    const stopped = {
      ...linear,
      name: "notes",
      label: "Notes",
      state: "stopped",
      detail: "The server exited",
    } as Connector;
    const failed = {
      ...linear,
      name: "db",
      label: "Database",
      state: "failed",
      detail: "Refused: bad key",
    } as Connector;
    render(<Connectors client={client([linear, stopped, failed], [])} />);
    const row = (await screen.findByText("Notes")).closest("li");
    expect(row?.textContent).toContain("stopped");
    expect(row?.textContent).not.toContain("paused");
    expect(within(row as HTMLElement).getByRole("note").className).toBe("muted");
    const bad = screen.getByText("Database").closest("li") as HTMLElement;
    expect(within(bad).getByRole("note").className).toBe(""); // a failure stays in full ink
    expect(screen.getByRole("button", { name: "Check Linear again" })).toBeTruthy();
    expect(screen.queryByText("linear")).toBeNull();
  });
});
