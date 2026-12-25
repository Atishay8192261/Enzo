import { describe, expect, it, mock } from "bun:test";
import { tipFor } from "@enzo/chat";
import type { Connector, ConnectorSpec } from "@enzo/sdk";
import { connectorsReply, parseConnector, signInWords } from "./commands.ts";
import { arrow, enter, fakeClient, gone, paste, press, screen, settle, until } from "./testing.tsx";

const working = (more: Partial<Connector> = {}): Connector => ({
  name: "notes",
  label: "Notes",
  transport: "http",
  where: "https://notes.example/mcp",
  has_key: true,
  sign_in: false,
  state: "working",
  detail: null,
  tools: [
    { name: "search_notes", title: "Find notes.", changes: false },
    { name: "add_note", title: "Add a note.", changes: true },
  ],
  ...more,
});

describe("/connectors add words (ADR 0062)", () => {
  it("reads a URL or a command, and which way a key goes", () => {
    expect(parseConnector(["notes", "https://n.example/mcp"])).toEqual({
      spec: { name: "notes", url: "https://n.example/mcp" },
      needsKey: false,
    });
    expect(parseConnector(["notes", "https://n.example/mcp", "--key"])).toEqual({
      spec: { name: "notes", url: "https://n.example/mcp" },
      needsKey: true,
    });
    expect(parseConnector(["crm", "--header", "X-Api-Key", "https://c.example/mcp"])).toEqual({
      spec: { name: "crm", url: "https://c.example/mcp", header: "X-Api-Key" },
      needsKey: true,
    });
    // After a command, every word is the command's own, even one that looks like ours.
    expect(parseConnector(["fs", "--env", "FS_TOKEN", "npx", "-y", "srv", "--key"])).toEqual({
      spec: { name: "fs", command: "npx", args: ["-y", "srv", "--key"], env: "FS_TOKEN" },
      needsKey: true,
    });
    expect(parseConnector(["notes", "https://n.example/mcp", "--sign-in"])).toEqual({
      spec: { name: "notes", url: "https://n.example/mcp", sign_in: true },
      needsKey: false,
    });
    // Signing in is for a URL, and instead of a key (ADR 0098).
    expect(parseConnector(["notes", "https://n.example/mcp", "--sign-in", "--key"])).toHaveProperty(
      "error",
    );
    expect(parseConnector(["fs", "--sign-in", "npx", "srv"])).toHaveProperty("error");
    expect(parseConnector(["notes"])).toHaveProperty("error");
    expect(parseConnector(["notes", "--env"])).toHaveProperty("error");
    expect(parseConnector(["notes", "https://n.example/mcp", "extra"])).toHaveProperty("error");
  });

  it("lists yours with their state, and says how to add one when there are none", () => {
    expect(connectorsReply([])).toContain("/connectors add <name> <url> --key");
    const failed = working({ name: "crm", state: "failed", detail: "could not connect" });
    expect(connectorsReply([working(), failed])).toBe(
      [
        "Your connectors:",
        "✓ notes · 2 tools · https://notes.example/mcp",
        "✗ crm: could not connect\nTry again: /connectors check crm",
      ].join("\n"),
    );
  });
});

describe("a popular service by its name alone (#230 D13)", () => {
  it("signs in at the service's own address", () => {
    expect(parseConnector(["Linear"])).toEqual({
      spec: { name: "linear", url: "https://mcp.linear.app/mcp", sign_in: true },
      needsKey: false,
    });
    expect(parseConnector(["linear", "https://other.example/mcp"])).toEqual({
      spec: { name: "linear", url: "https://other.example/mcp" },
      needsKey: false,
    });
    expect(parseConnector(["my-own-server"])).toHaveProperty("error"); // not one Enzo knows
    expect(parseConnector(["stripe"])).toEqual({
      spec: { name: "stripe", url: "https://mcp.stripe.com", sign_in: true },
      needsKey: false,
    });
    expect(parseConnector(["huggingface"])).toHaveProperty("error"); // not offered yet (ADR 0115)
  });

  it("says a service's tip while the user signs in there", () => {
    const words = signInWords("stripe", "http://x/auth", tipFor("https://mcp.stripe.com"));
    expect(words).toContain("Start with a sandbox");
    expect(words.split("\n").at(-1)).toBe("http://x/auth"); // the link keeps its own line
  });
});

describe("/connectors --sign-in (ADR 0098)", () => {
  const tools = working().tools;

  it("opens the link, shows the tools after the sign-in, and adds with the attempt's id", async () => {
    const spec = { name: "notes", url: "https://notes.example/mcp", sign_in: true };
    const startConnectorSignIn = mock(async (_spec: ConnectorSpec, _how?: { add?: boolean }) => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/mcp/l1",
    }));
    const connectorSignIn = mock(async (_id: string) => ({
      status: "connected" as const,
      message: null,
      preview: { name: "notes", label: "Notes", tools },
    }));
    const addConnector = mock(async (_spec: ConnectorSpec, _key: string | null) =>
      working({ has_key: false, sign_in: true }),
    );
    const checkConnector = mock(async () => ({ name: "notes", label: "Notes", tools }));
    const opened: string[] = [];
    await using s = await screen(
      fakeClient({ startConnectorSignIn, connectorSignIn, addConnector, checkConnector }),
      { openUrl: async (url) => void opened.push(url) },
    );
    await enter(s, "/connectors add notes https://notes.example/mcp --sign-in");
    const shown = await until(s, "Add this connector?");
    expect(opened).toEqual(["http://127.0.0.1:8787/auth/mcp/l1"]);
    expect(startConnectorSignIn).toHaveBeenCalledWith(spec, { add: false });
    expect(connectorSignIn).toHaveBeenCalledWith("l1");
    expect(checkConnector).not.toHaveBeenCalled(); // no key to try: the sign-in listed them
    expect(shown).toContain("Notes offers 2 tools: 1 only reads, 1 changes things");
    expect(addConnector).not.toHaveBeenCalled(); // nothing is added by signing in
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Added Notes: 2 tools.");
    expect(addConnector).toHaveBeenCalledWith({ ...spec, login_id: "l1" }, null, ["search_notes"]);
  });

  it("adds a service Enzo offers once signed in, with nothing more to answer (ADR 0120)", async () => {
    const startConnectorSignIn = mock(async () => ({ login_id: "l1", url: "http://x/auth" }));
    const connectorSignIn = mock(async (_id: string) => ({
      status: "connected" as const,
      message: null,
      preview: null,
      added: working({ name: "notion", label: "Notion", has_key: false, sign_in: true }),
    }));
    await using s = await screen(fakeClient({ startConnectorSignIn, connectorSignIn }));
    await enter(s, "/connectors add notion");
    const shown = await until(s, "Connected Notion: 2 tools.");
    expect(shown).not.toContain("Add this connector?");
    expect(startConnectorSignIn).toHaveBeenCalledWith(
      { name: "notion", url: "https://mcp.notion.com/mcp", sign_in: true },
      { add: true },
    );
  });

  it("says why a sign-in did not finish, and adds nothing", async () => {
    const connectorSignIn = mock(async (_id: string) => ({
      status: "failed" as const,
      message: "This server needs a client registered by hand; use a key for now",
      preview: null,
    }));
    const addConnector = mock(async () => working());
    await using s = await screen(fakeClient({ connectorSignIn, addConnector }));
    await enter(s, "/connectors add notes https://notes.example/mcp --sign-in");
    await until(s, "needs a client registered by hand; use a key for now");
    expect(addConnector).not.toHaveBeenCalled();
  });

  it("checks a signed-in server without a new sign-in, unless that ended", async () => {
    const ok = working({ has_key: false, sign_in: true });
    const over = { ...ok, state: "stopped" as const, detail: "The sign-in ended: sign in again" };
    const answers = [ok, over, ok];
    const signInAgainConnector = mock(async (_name: string) => ({
      login_id: "l2",
      url: "http://127.0.0.1:8787/auth/mcp/l2",
    }));
    const recheckConnector = mock(async () => answers.shift() ?? ok);
    const connectors = mock(async () => [ok]);
    await using s = await screen(
      fakeClient({ connectors, signInAgainConnector, recheckConnector }),
    );
    await enter(s, "/connectors check notes");
    await until(s, "✓ notes · 2 tools");
    expect(signInAgainConnector).not.toHaveBeenCalled();
    await enter(s, "/connectors check notes");
    while (answers.length > 0) await settle(s);
    expect(signInAgainConnector).toHaveBeenCalledWith("notes");
    await enter(s, "/connectors remove notes");
    await until(s, "Removed Notes and its sign-in from this computer.");
  });

  it("Esc cancels a sign-in that waits, in Enzo too", async () => {
    const connectorSignIn = mock(async (_id: string) => ({
      status: "pending" as const,
      message: null,
      preview: null,
    }));
    const cancelConnectorSignIn = mock(async (_id: string) => ({
      status: "failed" as const,
      message: null,
      preview: null,
    }));
    await using s = await screen(fakeClient({ connectorSignIn, cancelConnectorSignIn }));
    await enter(s, "/connectors add notes https://notes.example/mcp --sign-in");
    await until(s, "(Esc cancels)");
    await press(s, "ESCAPE");
    await until(s, "The sign-in was cancelled.");
    expect(cancelConnectorSignIn).toHaveBeenCalledTimes(1);
  });
});

describe("/connectors (ADR 0062)", () => {
  it("shows a server's tools first and adds it only on a yes", async () => {
    const checkConnector = mock(async (spec: ConnectorSpec, _key: string | null) => ({
      name: spec.name,
      label: "Notes",
      tools: working().tools,
    }));
    const addConnector = mock(async (_spec: ConnectorSpec, _key: string | null) => working());
    await using s = await screen(fakeClient({ checkConnector, addConnector }));
    await enter(s, "/connectors add notes https://notes.example/mcp");
    const shown = await until(s, "Add this connector?");
    expect(shown).toContain("Notes offers 2 tools: 1 only reads, 1 changes things");
    expect(shown).toContain("✎ add_note: Add a note.");
    expect(checkConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://notes.example/mcp" },
      null,
    );
    expect(addConnector).not.toHaveBeenCalled(); // nothing is added by looking
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Added Notes: 2 tools.");
    expect(addConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://notes.example/mcp" },
      null,
      ["search_notes"],
    );
  });

  it("keeps a quoted path with spaces in one argument, and says when a quote is open", async () => {
    const checkConnector = mock(async (spec: ConnectorSpec, _key: string | null) => ({
      name: spec.name,
      label: "Fs",
      tools: working().tools,
    }));
    await using s = await screen(fakeClient({ checkConnector }));
    await enter(s, `/connectors add fs node "/Users/me/My  Notes/srv.js"`); // two spaces
    await until(s, "Add this connector?");
    expect(checkConnector).toHaveBeenCalledWith(
      { name: "fs", command: "node", args: ["/Users/me/My  Notes/srv.js"] },
      null,
    );
    await press(s, "ESCAPE");
    await enter(s, `/connectors add fs node "/Users/me/My Notes`);
    await until(s, "A quote is not closed");
    expect(checkConnector).toHaveBeenCalledTimes(1);
  });

  it("takes the address whole, but groups quotes inside a command's arguments", async () => {
    const checkConnector = mock(async (spec: ConnectorSpec, _key: string | null) => ({
      name: spec.name,
      label: "T",
      tools: working().tools,
    }));
    await using s = await screen(fakeClient({ checkConnector }));
    await enter(s, "/connectors add t https://t.example/mcp?who=o'neil");
    await until(s, "Add this connector?");
    expect(checkConnector).toHaveBeenLastCalledWith(
      { name: "t", url: "https://t.example/mcp?who=o'neil" },
      null,
    );
    await press(s, "ESCAPE");
    await enter(s, `/connectors add t node srv.js https://e.example/?q="My Notes"`);
    await until(s, "Add this connector?");
    expect(checkConnector).toHaveBeenLastCalledWith(
      { name: "t", command: "node", args: ["srv.js", "https://e.example/?q=My Notes"] },
      null,
    );
  });

  it("asks for a key hidden, never on screen, and adds nothing when the user says no", async () => {
    const key = "notes-key-0000000000";
    const checkConnector = mock(async (spec: ConnectorSpec, _key: string | null) => ({
      name: spec.name,
      label: "Notes",
      tools: working().tools,
    }));
    const addConnector = mock(async () => working());
    await using s = await screen(fakeClient({ checkConnector, addConnector }));
    await enter(s, "/connectors add notes https://notes.example/mcp --key");
    await until(s, "Paste your key for notes (hidden)");
    await paste(s, key);
    const typed = await until(s, "20 characters");
    expect(typed).not.toContain(key);
    await press(s, "RETURN");
    await until(s, "Add this connector?");
    expect(checkConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://notes.example/mcp" },
      key,
    );
    await press(s, "RETURN"); // the first choice: don't add it
    const after = await until(s, "Did not add Notes. Nothing was saved.");
    expect(addConnector).not.toHaveBeenCalled();
    expect(after).not.toContain(key);
  });

  it("says plainly why a server could not be checked, and checks or removes a saved one", async () => {
    const checkConnector = mock(async () => {
      throw new Error(
        "/connectors/check failed: HTTP 422: Notes refused the connection (HTTP 401)",
      );
    });
    const recheckConnector = mock(async () =>
      working({ state: "failed", detail: "could not connect to Notes (ConnectError)" }),
    );
    const removeConnector = mock(async (_name: string) => {});
    await using s = await screen(fakeClient({ checkConnector, recheckConnector, removeConnector }));
    await enter(s, "/connectors add notes https://notes.example/mcp");
    await until(s, "Notes refused the connection (HTTP 401)");
    await gone(s, "Add this connector?");
    await enter(s, "/connectors check notes");
    await until(s, "Try again: /connectors check notes");
    await enter(s, "/connectors remove notes");
    await until(s, "Removed notes: its tools and its key are gone.");
    expect(removeConnector).toHaveBeenCalledWith("notes");
    await enter(s, "/connectors frobnicate");
    await settle(s);
    await until(s, "Usage: /connectors");
  });
});

describe("/connectors on|off (ADR 0062)", () => {
  it("turns one tool off, says so, and lists which are off", async () => {
    const off = working({
      tools: [
        { name: "search_notes", title: "Find notes.", changes: false, on: true },
        { name: "add_note", title: "Add a note.", changes: true, on: false },
      ],
    });
    const setConnectorTool = mock(async () => off);
    await using s = await screen(fakeClient({ setConnectorTool }));
    await enter(s, "/connectors off notes add_note");
    const shown = await until(s, "Turned off notes add_note: Enzo won't use it.");
    expect(setConnectorTool).toHaveBeenCalledWith("notes", "add_note", false);
    expect(shown).toContain("✓ notes · 2 tools (off: add_note) · https://notes.example/mcp");
    expect(connectorsReply([working()])).toContain("✓ notes · 2 tools · ");
  });
});
