import { describe, expect, it } from "vitest";
import { GatewayClient, GatewayError, GatewayUnreachableError } from "./client.ts";

interface Seen {
  url: string;
  init: RequestInit;
}

function fakeFetch(
  respond: (url: string, init: RequestInit) => Response,
  seen: Seen[] = [],
): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    seen.push({ url: String(input), init: init ?? {} });
    return respond(String(input), init ?? {});
  }) as typeof fetch;
}

const sse = (body: string) =>
  new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });

describe("GatewayClient", () => {
  it("streams a turn as typed events and sends the token", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo/",
      token: "s3cret",
      fetch: fakeFetch(
        () =>
          sse(
            'event: text\ndata: {"text":"hi"}\n\nevent: done\ndata: {"stop":"final_answer","text":"hi","steps":1,"cost_usd":0.001,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}}\n\n',
          ),
        seen,
      ),
    });
    const events = [];
    for await (const e of client.send("c-1", "hello", { timezone: "UTC", device: "web" }))
      events.push(e);
    expect(events.map((e) => e.type)).toEqual(["text", "done"]);
    expect(seen[0]?.url).toBe("http://enzo/conversations/c-1/turns");
    const headers = seen[0]?.init.headers as Record<string, string> | undefined;
    expect(headers?.authorization).toBe("Bearer s3cret");
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({
      message: "hello",
      timezone: "UTC",
      device: "web",
    });
  });

  it("uploads an image as raw bytes, its name in a header, and sends its id", async () => {
    const seen: Seen[] = [];
    const kept = { id: "img_0123456789abcdef", media_type: "image/png", width: 2, height: 1 };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      token: "t",
      fetch: fakeFetch(
        (url) =>
          url.endsWith("/images")
            ? Response.json(kept, { status: 201 })
            : sse('event: error\ndata: {"message":"x"}\n\n'),
        seen,
      ),
    });
    const bytes = new Uint8Array([137, 80, 78, 71]);
    const got = await client.uploadImage(bytes, {
      source: "file",
      name: "Screen Shot 1.png",
      type: "image/png",
    });
    expect(got.id).toBe(kept.id);
    expect(seen[0]?.url).toBe("http://enzo/images");
    expect(seen[0]?.init.body).toBe(bytes);
    expect(seen[0]?.init.headers).toEqual({
      "content-type": "image/png",
      "x-enzo-image-source": "file",
      "x-enzo-image-name": "Screen%20Shot%201.png",
      authorization: "Bearer t",
    });
    for await (const _ of client.send("c-1", "what is it?", { images: [got.id] })) {
      // drain
    }
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({
      message: "what is it?",
      images: [kept.id],
    });
  });

  it("asks whether voice notes work and sends a recording as raw bytes", async () => {
    const seen: Seen[] = [];
    const said = { text: "Buy milk", seconds: 2.5, cost_usd: 0.0001875, model: "gpt-transcribe" };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      token: "t",
      fetch: fakeFetch(
        (_url, init) =>
          init.method === "POST"
            ? Response.json(said)
            : Response.json({ available: false, reason: "No key.", account: "OpenAI" }),
        seen,
      ),
    });
    expect((await client.voice()).reason).toBe("No key.");
    const bytes = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3]);
    expect(await client.transcribe(bytes)).toEqual(said);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/voice",
      "POST http://enzo/voice",
    ]);
    expect(seen[1]?.init.body).toBe(bytes);
    expect(seen[1]?.init.headers).toEqual({
      "content-type": "application/octet-stream",
      authorization: "Bearer t",
    });
  });

  it("reads Home in one request and dismisses, hides and shows what the user chooses", async () => {
    const seen: Seen[] = [];
    const home = {
      setup: null,
      needs_you: [],
      today: null,
      happened: [],
      suggestions: [],
      panels: [],
    };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        (url) =>
          url.includes("/home?") || url.endsWith("/home")
            ? Response.json(home)
            : new Response(null, { status: 204 }),
        seen,
      ),
    });
    expect(await client.home("Europe/Paris")).toEqual(home);
    await client.home();
    await client.dismissHappened("task:c1:1");
    await client.dismissHappened("deadline:abc123");
    await client.dismissConnect("google");
    await client.hidePanel("goals");
    await client.showPanel("goals");
    await client.saveHomeLayout(["saved", "goals"], ["goals"]);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/home?timezone=Europe%2FParis",
      "GET http://enzo/home",
      "POST http://enzo/home/happened/task%3Ac1%3A1/dismiss",
      "POST http://enzo/home/happened/deadline%3Aabc123/dismiss",
      "POST http://enzo/home/connect/google/dismiss",
      "POST http://enzo/home/panels/goals/hide",
      "POST http://enzo/home/panels/goals/show",
      "PUT http://enzo/home/layout",
    ]);
  });

  it("answers a panel preview, refreshes, moves and removes panels", async () => {
    const seen: Seen[] = [];
    const panel = { key: "7", builtin: false, title: "Packages", state: "on", blocks: [] };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        (_url, init) =>
          init.method === "DELETE" ? new Response(null, { status: 204 }) : Response.json(panel),
        seen,
      ),
    });
    expect(await client.addPanel(7, "tok-1")).toEqual(panel);
    await client.refreshPanel(7);
    await client.movePanel(7, "up");
    await client.deletePanel(7);
    expect(seen.map((s) => `${s.init.method} ${s.url} ${s.init.body ?? ""}`)).toEqual([
      'POST http://enzo/panels/7/add {"token":"tok-1"}',
      "POST http://enzo/panels/7/refresh ",
      'PATCH http://enzo/panels/7 {"move":"up"}',
      "DELETE http://enzo/panels/7 ",
    ]);
  });

  it("passes a panel event from the stream", async () => {
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => sse('event: panel\ndata: {"panel":7,"state":"failed"}\n\n')),
    });
    const got = [];
    for await (const e of client.events()) got.push(e);
    expect(got).toEqual([{ kind: "panel", panel: 7, state: "failed" }]);
  });

  it("asks for the daily brief now, in the app's zone", async () => {
    const seen: Seen[] = [];
    const now = { headline: "Fri 4 Dec: 2 events.", text: "Fri 4 Dec: 2 events.\n\n…" };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(now), seen),
    });
    expect(await client.brief("America/Los_Angeles")).toEqual(now);
    await client.brief();
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/brief?timezone=America%2FLos_Angeles",
      "GET http://enzo/brief",
    ]);
  });

  it("saves the user's own edit of a playbook as JSON, with what they saw", async () => {
    const seen: Seen[] = [];
    const saved = { name: "fix-code", text: "title: x", seen: "abc" };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(saved), seen),
    });
    expect(await client.savePlaybook("fix-code", "title: x", null)).toEqual(saved);
    expect(`${seen[0]?.init.method} ${seen[0]?.url}`).toBe("PUT http://enzo/playbooks/fix-code");
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({ text: "title: x", seen: null });
    expect(new Headers(seen[0]?.init.headers).get("content-type")).toBe("application/json");
  });

  it("reads and changes the persona: name and preset, own words with what was seen (ADR 0081)", async () => {
    const seen: Seen[] = [];
    const persona = { name: "Jarvis", preset: "own", problem: null, presets: [], name_limit: 24 };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(persona), seen),
    });
    expect(await client.persona()).toEqual(persona);
    await client.choosePersona({ name: "Jarvis" });
    await client.savePersonaWords("Talk like a ship's cook.", "h1");
    await client.openPersona();
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/persona",
      "PUT http://enzo/persona",
      "PUT http://enzo/persona/words",
      "POST http://enzo/persona/open",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ name: "Jarvis" }); // the preset stays
    expect(JSON.parse(String(seen[2]?.init.body))).toEqual({
      text: "Talk like a ship's cook.",
      seen: "h1",
    });
  });

  it("reads, turns on, tests and turns off phone pings (ADR 0083)", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ sent: true }), seen),
    });
    await client.phone();
    await client.phoneOn();
    await client.phoneOn("https://ntfy.example.com");
    expect(await client.phoneTest()).toBe(true);
    await client.phoneOff();
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/phone",
      "PUT http://enzo/phone",
      "PUT http://enzo/phone",
      "POST http://enzo/phone/test",
      "DELETE http://enzo/phone",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({});
    expect(JSON.parse(String(seen[2]?.init.body))).toEqual({ server: "https://ntfy.example.com" });
  });

  it("sets up, unlocks, locks, adds and deletes logins (ADR 0093)", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ set_up: true, unlocked: true, logins: [] }), seen),
    });
    await client.logins();
    await client.loginsSetup("a passphrase!");
    await client.loginsUnlock("a passphrase!");
    await client.loginAdd("https://example.com", "ada", "pw-secret");
    await client.loginsLock();
    await client.loginAdd("https://figma.com", "ada@gmail.com", "", "google");
    await client.loginDelete("a/b");
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/logins",
      "POST http://enzo/logins/setup",
      "POST http://enzo/logins/unlock",
      "POST http://enzo/logins",
      "POST http://enzo/logins/lock",
      "POST http://enzo/logins",
      "DELETE http://enzo/logins/a%2Fb",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ passphrase: "a passphrase!" });
    expect(JSON.parse(String(seen[3]?.init.body))).toEqual({
      site: "https://example.com",
      username: "ada",
      password: "pw-secret",
    });
    // Another way to sign in sends its method and no password at all (gap 11).
    expect(JSON.parse(String(seen[5]?.init.body))).toEqual({
      site: "https://figma.com",
      username: "ada@gmail.com",
      method: "google",
    });
  });

  it("reads and sets quiet hours, quiet days and Feed-only kinds (ADR 0071, 0095)", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ start: null }), seen),
    });
    await client.quiet();
    await client.setQuiet("22:00", "07:30");
    await client.setQuietDays(["sat", "sun"]);
    await client.setQuietFeedOnly(["watch"]);
    await client.quietOff();
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/quiet",
      "PUT http://enzo/quiet",
      "PUT http://enzo/quiet",
      "PUT http://enzo/quiet",
      "DELETE http://enzo/quiet",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ start: "22:00", end: "07:30" });
    expect(JSON.parse(String(seen[2]?.init.body))).toEqual({ days: ["sat", "sun"] });
    expect(JSON.parse(String(seen[3]?.init.body))).toEqual({ feed_only: ["watch"] });
  });

  it("reads and switches draft replies (ADR 0082)", async () => {
    const seen: Seen[] = [];
    const state = { on: true, words: "Draft replies are on." };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(state), seen),
    });
    expect(await client.draftReplies()).toEqual(state);
    expect(await client.setDraftReplies(true)).toEqual(state);
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/brief/drafts",
      "PUT http://enzo/brief/drafts",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ on: true });
  });

  it("reads and switches keeping sensitive topics out of memory (ADR 0089)", async () => {
    const seen: Seen[] = [];
    const state = { on: true, words: "Enzo keeps sensitive topics out of memory." };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(state), seen),
    });
    expect(await client.sensitiveTopics()).toEqual(state);
    expect(await client.setSensitiveTopics(true)).toEqual(state);
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/memory/sensitive",
      "PUT http://enzo/memory/sensitive",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ on: true });
  });

  it("turns a memory quiet or loud with a PUT (ADR 0094)", async () => {
    const seen: Seen[] = [];
    const memory = { id: 7, text: "Saw Dr. Lee about my knee.", quiet: true };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json(memory), seen),
    });
    expect(await client.setMemoryQuiet(7, true)).toEqual(memory);
    expect(`${seen[0]?.init.method} ${seen[0]?.url}`).toBe("PUT http://enzo/memory/7/quiet");
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({ quiet: true });
  });

  it("reads and keeps what the user is called as a memory", async () => {
    const seen: Seen[] = [];
    const memory = { id: 3, text: "Goes by Atie.", kind: "about", about: "name" };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ memory }), seen),
    });
    expect(await client.name()).toEqual(memory);
    expect(await client.callMe("Atie")).toEqual(memory);
    expect(seen.map((s) => `${s.init.method ?? "GET"} ${s.url}`)).toEqual([
      "GET http://enzo/memory/name",
      "PUT http://enzo/memory/name",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ name: "Atie" });
  });

  it("checks, adds, re-checks and removes a connector, its key only in the body", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({}), seen),
    });
    const spec = { name: "my-notes", url: "https://notes.example/mcp" };
    await client.checkConnector(spec, "k-123");
    await client.addConnector(spec, null, ["search_notes"]);
    await client.recheckConnector("my-notes");
    await client.setConnectorTool("my-notes", "add_note", false);
    await client.removeConnector("my-notes");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "POST http://enzo/connectors/check",
      "POST http://enzo/connectors",
      "POST http://enzo/connectors/my-notes/check",
      "PUT http://enzo/connectors/my-notes/tools/add_note",
      "DELETE http://enzo/connectors/my-notes",
    ]);
    expect(JSON.parse(String(seen[3]?.init.body))).toEqual({ on: false });
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({ ...spec, key: "k-123" });
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({
      ...spec,
      key: null,
      reads: ["search_notes"],
    });
    expect(seen.some((s) => s.url.includes("k-123"))).toBe(false); // never in an address
  });

  it("signs in to a connector by an attempt: start, poll, and again for a saved one", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({}), seen),
    });
    const spec = { name: "my-notes", url: "https://notes.example/mcp", sign_in: true };
    await client.startConnectorSignIn(spec);
    await client.connectorSignIn("a/b");
    await client.signInAgainConnector("my-notes");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "POST http://enzo/connectors/sign-in",
      "GET http://enzo/connectors/sign-in/a%2Fb",
      "POST http://enzo/connectors/my-notes/sign-in",
    ]);
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual(spec);
  });

  it("deletes a playbook only as the app showed it, when it says what it showed", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => new Response(null, { status: 204 }), seen),
    });
    await client.deletePlaybook("fix-code", "abc");
    await client.deletePlaybook("fix-code");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "DELETE http://enzo/playbooks/fix-code?seen=abc",
      "DELETE http://enzo/playbooks/fix-code",
    ]);
  });

  it("reaches the Library and uploads a document with its name in a header", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        () => Response.json({ items: [], folder: "~/Enzo", by_meaning: false }),
        seen,
      ),
    });
    await client.library("lease rent", "document");
    await client.library();
    await client.keepInLibrary("notes/a.md");
    await client.libraryText(3);
    await client.removeFromLibrary(3);
    const bytes = new Uint8Array([37, 80, 68, 70]);
    await client.uploadDocument(bytes, { name: "My lease.pdf", type: "application/pdf" });
    await client.uploadDocument(bytes, { name: "scan.pdf", temporary: true });
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/library?q=lease+rent&kind=document",
      "GET http://enzo/library",
      "POST http://enzo/library",
      "GET http://enzo/library/3/text",
      "DELETE http://enzo/library/3",
      "POST http://enzo/documents",
      "POST http://enzo/documents?temporary=true",
    ]);
    expect(JSON.parse(String(seen[2]?.init.body))).toEqual({ path: "notes/a.md" });
    expect(seen[5]?.init.body).toBe(bytes);
    expect(seen[5]?.init.headers).toEqual({
      "content-type": "application/pdf",
      "x-enzo-file-name": "My%20lease.pdf",
    });
  });

  it("uploads a document as a stream, read only as it is sent", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ path: "Documents/call.m4a" }), seen),
    });
    const stream = new Blob([new Uint8Array([1, 2, 3])]).stream();
    await client.uploadDocument(stream, { name: "call.m4a" });
    expect(seen[0]?.init.body).toBe(stream);
    // The fetch standard requires it for a stream body (browsers refuse one without it).
    const init: (RequestInit & { duplex?: string }) | undefined = seen[0]?.init;
    expect(init?.duplex).toBe("half");
  });

  it("reports HTTP errors with the server's reason before any streaming", async () => {
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() =>
        Response.json({ detail: "a turn is already running" }, { status: 409 }),
      ),
    });
    const stream = client.send("c-1", "hello");
    await expect(stream.next()).rejects.toMatchObject({
      name: "GatewayError",
      status: 409,
      message: expect.stringContaining("a turn is already running"),
    });
  });

  it("says plainly when the gateway can't be reached at all (#44)", async () => {
    const refused = new TypeError("Unable to connect. Is the computer able to access the url?");
    const client = new GatewayClient({
      baseUrl: "http://127.0.0.1:8787/",
      fetch: async () => {
        throw refused;
      },
    });
    const failure = await client.health().catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(GatewayUnreachableError);
    expect(failure).toBeInstanceOf(GatewayError); // callers that catch GatewayError still do
    expect(failure).toMatchObject({
      message: "Can't reach Enzo at 127.0.0.1:8787",
      url: "http://127.0.0.1:8787",
      cause: refused,
    });
    await expect(client.send("c-1", "hi").next()).rejects.toBeInstanceOf(GatewayUnreachableError);
  });

  it("says plainly when the gateway dies while answering, never the socket's own words (#421)", async () => {
    const reset = Object.assign(
      new Error(
        "The socket connection was closed unexpectedly. For more information, pass `verbose: true` in the second argument to fetch()",
      ),
      { code: "ECONNRESET" },
    );
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(new TextEncoder().encode(": open\n\n"));
        c.error(reset);
      },
    });
    const client = new GatewayClient({
      baseUrl: "http://127.0.0.1:8881",
      fetch: fakeFetch(
        () => new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } }),
      ),
    });
    const failure = await client
      .send("c-1", "hi")
      .next()
      .catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(GatewayUnreachableError);
    expect(failure).toMatchObject({ message: "Can't reach Enzo at 127.0.0.1:8881", cause: reset });
  });

  it("leaves a request the caller stopped as it is, not as a connection problem", async () => {
    const stop = new AbortController();
    const aborted = new DOMException("The operation was aborted.", "AbortError");
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: async () => {
        stop.abort();
        throw aborted;
      },
    });
    await expect(client.health(stop.signal)).rejects.toBe(aborted);
  });

  it("lists, renames and trashes chats, and can start one with a model (#38)", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((_url, init) => {
        if (init.method === "GET") return Response.json([{ id: "c1", title: "Plan" }]);
        if (init.method === "POST") return Response.json({ id: "c2", brain: "fast" });
        return new Response(null, { status: 204 });
      }, seen),
    });
    expect(await client.conversations(5)).toEqual([{ id: "c1", title: "Plan" }]);
    await client.renameConversation("c 1", "Weekly plan");
    await client.deleteConversation("c1");
    await client.createConversation("main", undefined, "fast");
    await client.createConversation("main");
    await client.createConversation("main", undefined, null, true);
    await client.keepConversation("c 1");
    await client.searchConversations("bike & lock", 5);
    await client.findFiles("plan & co");
    await client.trashedConversations(5);
    await client.restoreConversation("c 1");
    expect(seen.map((x) => `${x.init.method} ${x.url} ${x.init.body ?? ""}`)).toEqual([
      "GET http://enzo/conversations?limit=5 ",
      'PATCH http://enzo/conversations/c%201 {"title":"Weekly plan"}',
      "DELETE http://enzo/conversations/c1 ",
      'POST http://enzo/conversations {"kind":"main","brain":"fast"}',
      'POST http://enzo/conversations {"kind":"main"}',
      'POST http://enzo/conversations {"kind":"main","temporary":true}',
      "PUT http://enzo/conversations/c%201/keep ",
      "GET http://enzo/conversations/search?q=bike+%26+lock&limit=5 ",
      "GET http://enzo/files?q=plan+%26+co ",
      "GET http://enzo/conversations/trash?limit=5 ",
      "POST http://enzo/conversations/c%201/restore ",
    ]);
  });

  it("deletes a trashed chat forever, or empties the trash, and says how many went", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url) => Response.json({ chats: url.endsWith("/trash") ? 3 : 1 }), seen),
    });
    expect(await client.deleteForever("c 1")).toBe(1);
    expect(await client.emptyTrash()).toBe(3);
    expect(seen.map((x) => `${x.init.method} ${x.url}`)).toEqual([
      "DELETE http://enzo/conversations/trash/c%201",
      "DELETE http://enzo/conversations/trash",
    ]);
  });

  it("opens the main chat, pins a chat, and keeps, lists and closes ideas (ADR 0059)", async () => {
    const seen: Seen[] = [];
    const idea = { id: 3, text: "Learn the cello", status: "open" };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (url.endsWith("/conversations/main")) return Response.json({ id: "m1" });
        if (url.includes("/pin")) return new Response(null, { status: 204 });
        if (url.endsWith("/fork")) return Response.json({ id: "f1", title: "a (fork)" });
        if (url.endsWith("/export")) return Response.json({ path: "Exports/a.md", name: "a.md" });
        if (init.method === "GET") return Response.json([idea]);
        return Response.json(idea);
      }, seen),
    });
    expect(await client.mainChat()).toBe("m1");
    await client.pinConversation("c 1");
    expect(await client.forkConversation("c 1", 2)).toEqual({ id: "f1", title: "a (fork)" });
    await client.forkConversation("c 1");
    expect((await client.exportConversation("c 1", "Europe/London")).path).toBe("Exports/a.md");
    await client.exportConversation("c 1");
    expect(await client.ideas()).toEqual([idea]);
    await client.ideas("closed");
    expect(await client.addIdea("Learn the cello")).toEqual(idea);
    await client.closeIdea(3, "dismissed");
    expect(seen.map((x) => `${x.init.method} ${x.url} ${x.init.body ?? ""}`)).toEqual([
      "POST http://enzo/conversations/main ",
      "PUT http://enzo/conversations/c%201/pin ",
      'POST http://enzo/conversations/c%201/fork {"turns":2}',
      "POST http://enzo/conversations/c%201/fork {}",
      'POST http://enzo/conversations/c%201/export {"timezone":"Europe/London"}',
      "POST http://enzo/conversations/c%201/export {}",
      "GET http://enzo/ideas?which=open ",
      "GET http://enzo/ideas?which=closed ",
      'POST http://enzo/ideas {"text":"Learn the cello"}',
      'PATCH http://enzo/ideas/3 {"status":"dismissed"}',
    ]);
  });

  it("asks whether setup was finished, finishes it and checks the Mac permissions", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url) => {
        if (url.endsWith("/setup/desktop")) {
          return Response.json({
            ok: false,
            checks: [{ ok: false, line: "Accessibility is off" }],
          });
        }
        return Response.json({ done: url.endsWith("/done"), finished_at: null, mac: true });
      }, seen),
    });
    expect((await client.setup()).done).toBe(false);
    expect((await client.finishSetup()).done).toBe(true);
    expect((await client.desktopPermissions()).checks[0]?.line).toBe("Accessibility is off");
    expect(seen.map((x) => `${x.init.method} ${x.url}`)).toEqual([
      "GET http://enzo/setup",
      "POST http://enzo/setup/done",
      "GET http://enzo/setup/desktop",
    ]);
  });

  it("asks for a newer Enzo and installs exactly the version shown, as JSON", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        (_url, init) =>
          init.method === "POST"
            ? Response.json({ version: "0.3.0", restarting: true })
            : Response.json({
                current: "0.2.3",
                latest: "0.3.0",
                available: true,
                can_update: true,
                how: null,
                notes: "https://github.com/Atishay8192261/Enzo/releases/tag/v0.3.0",
              }),
        seen,
      ),
    });
    const found = await client.update();
    expect(found.available && found.can_update).toBe(true);
    expect(await client.applyUpdate(found.latest ?? "")).toEqual({
      version: "0.3.0",
      restarting: true,
    });
    expect(seen.map((x) => `${x.init.method} ${x.url} ${x.init.body ?? ""}`)).toEqual([
      "GET http://enzo/update ",
      'POST http://enzo/update {"version":"0.3.0"}',
    ]);
    // JSON, never a CORS-simple body: a web page cannot post it unasked.
    expect(new Headers(seen[1]?.init.headers).get("content-type")).toBe("application/json");
  });

  it("asks what Enzo spent in the user's zone", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ zone: "Asia/Kolkata", days: 7 }), seen),
    });
    expect((await client.spending("Asia/Kolkata", 7)).zone).toBe("Asia/Kolkata");
    await client.spending("America/Los_Angeles");
    expect(seen.map((x) => `${x.init.method} ${x.url}`)).toEqual([
      "GET http://enzo/usage?zone=Asia%2FKolkata&days=7",
      "GET http://enzo/usage?zone=America%2FLos_Angeles&days=30",
    ]);
  });

  it("asks for the import prompt, reads a paste and saves the picked rows (ADR 0064)", async () => {
    const seen: Seen[] = [];
    const row = {
      n: 1,
      text: "Likes tea",
      kind: "preference",
      mark: null,
      note: null,
      checked: true,
      learned: null,
    };
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (init.method === "GET") return Response.json({ prompt: "List everything" });
        if (url.endsWith("/save")) return Response.json({ memories: 1, people: 0, skipped: [] });
        return Response.json({ rows: [row] });
      }, seen),
    });
    expect(await client.importPrompt()).toBe("List everything");
    expect(await client.readImport("ChatGPT", "- Likes tea")).toEqual([row]);
    expect((await client.saveImport("ChatGPT", "- Likes tea", [1])).memories).toBe(1);
    expect(seen.map((x) => `${x.init.method} ${x.url} ${x.init.body ?? ""}`)).toEqual([
      "GET http://enzo/memory/import ",
      'POST http://enzo/memory/import {"source":"ChatGPT","paste":"- Likes tea"}',
      'POST http://enzo/memory/import/save {"source":"ChatGPT","paste":"- Likes tea","picked":[1]}',
    ]);
  });

  it("handles empty 204 replies", async () => {
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => new Response(null, { status: 204 })),
    });
    await expect(client.decide("c", "appr_1", true)).resolves.toBeUndefined();
    await expect(client.chooseBrain("c", null)).resolves.toBeUndefined();
  });

  it("escapes ids in paths", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => new Response(null, { status: 204 }), seen),
    });
    await client.decide("c/../x", "a b", false);
    expect(seen[0]?.url).toBe("http://enzo/conversations/c%2F..%2Fx/approvals/a%20b");
  });

  it("connects, checks and disconnects provider accounts", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        (url) =>
          url.endsWith("/check")
            ? Response.json({ ok: false, detail: "xai rejected this key" })
            : new Response(null, { status: 204 }),
        seen,
      ),
    });
    await client.connect("xai", "fake-key-000000");
    await expect(client.checkConnection("xai")).resolves.toEqual({
      ok: false,
      detail: "xai rejected this key",
    });
    await client.disconnect("x/y");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "PUT http://enzo/connections/xai",
      "POST http://enzo/connections/xai/check",
      "DELETE http://enzo/connections/x%2Fy",
    ]);
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({ api_key: "fake-key-000000" });
  });

  it("sets up a Google client and signs in with Google", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (init.method === "PUT") return new Response(null, { status: 204 });
        if (init.method === "POST") {
          return Response.json({ login_id: "L1", url: "http://127.0.0.1:8787/auth/google/L1" });
        }
        return Response.json({ status: "connected", message: `seen ${url}` });
      }, seen),
    });
    await client.setGoogleClient('{"installed":{}}');
    const started = await client.startGoogleSignIn("read");
    expect(started.login_id).toBe("L1");
    await expect(client.googleSignIn("L/1")).resolves.toEqual({
      status: "connected",
      message: "seen http://enzo/connections/google/sign-in/L%2F1",
    });
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "PUT http://enzo/connections/google/client",
      "POST http://enzo/connections/google/sign-in",
      "GET http://enzo/connections/google/sign-in/L%2F1",
    ]);
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({ client: '{"installed":{}}' });
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ access: "read" });
  });

  it("starts GitHub sign-in with a code or in the browser, then polls and cancels it", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url) => {
        if (url.endsWith("/sign-in")) {
          return Response.json({
            login_id: "gh/1",
            verification_url: "https://github.com/login/device",
            user_code: "ABCD-1234",
            interval: 5,
            expires_in: 900,
          });
        }
        return Response.json({ status: "connected", message: "Connected GitHub as octocat." });
      }, seen),
    });
    const started = await client.startGitHubSignIn();
    expect(started).toEqual({
      login_id: "gh/1",
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 5,
      expires_in: 900,
    });
    await expect(client.gitHubSignIn("gh/1")).resolves.toEqual({
      status: "connected",
      message: "Connected GitHub as octocat.",
    });
    await expect(client.cancelGitHubSignIn("gh/1")).resolves.toEqual({
      status: "connected",
      message: "Connected GitHub as octocat.",
    });
    await client.startGitHubSignIn(true);
    expect([seen[0], seen[3]].map((s) => JSON.parse(String(s?.init.body)))).toEqual([
      { browser: false },
      { browser: true },
    ]);
    expect(seen.slice(0, 3).map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "POST http://enzo/connections/github/sign-in",
      "POST http://enzo/connections/github/sign-in/gh%2F1",
      "DELETE http://enzo/connections/github/sign-in/gh%2F1",
    ]);
    expect(seen[1]?.init.body).toBeUndefined();
    expect(seen[2]?.init.body).toBeUndefined();
  });

  it("reports a rejected key with the server's reason and never the key", async () => {
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() =>
        Response.json({ detail: "anthropic rejected this key" }, { status: 422 }),
      ),
    });
    const error = await client.connect("anthropic", "fake-key-000000").catch((e: unknown) => e);
    expect(error).toMatchObject({ status: 422 });
    expect(String((error as Error).message)).toContain("anthropic rejected this key");
    expect(String((error as Error).message)).not.toContain("fake-key");
  });

  it("turns validation errors into field: reason", async () => {
    const detail = [
      { type: "string_too_short", loc: ["body", "api_key"], msg: "too short" },
      { type: "missing", loc: ["body"], msg: "Field required" },
    ];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() => Response.json({ detail }, { status: 422 })),
    });
    await expect(client.connect("xai", "x")).rejects.toThrow(
      "/connections/xai failed: HTTP 422: api_key: too short; Field required",
    );
  });

  it("keeps GatewayError exported for callers", () => {
    expect(new GatewayError("x", 500).status).toBe(500);
  });
});

describe("goals (spec §6.4)", () => {
  it("lists the open ones, or the closed ones", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        () => Response.json({ goals: [{ id: 1, title: "Renew my passport" }], file: null }),
        seen,
      ),
    });
    expect((await client.goals()).goals.map((g) => g.title)).toEqual(["Renew my passport"]);
    await client.goals("closed");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/goals?which=open",
      "GET http://enzo/goals?which=closed",
    ]);
  });
});

describe("images kept earlier (ADR 0033)", () => {
  it("reads one back by its id, with the token, so an old chat can show it", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      token: "t0k",
      fetch: fakeFetch(() => new Response("PNG"), seen),
    });
    expect(await (await client.image("img_ab/c")).text()).toBe("PNG");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/images/img_ab%2Fc",
    ]);
    expect((seen[0]?.init.headers as Record<string, string> | undefined)?.authorization).toBe(
      "Bearer t0k",
    );
  });
});

describe("files a reply made (ADR 0038)", () => {
  it("downloads one with the token, each part of its path escaped", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      token: "t0k",
      fetch: fakeFetch(() => new Response("# Plan"), seen),
    });
    const blob = await client.file("my notes/plan #1.md");
    expect(await blob.text()).toBe("# Plan");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/files/my%20notes/plan%20%231.md",
    ]);
    expect((seen[0]?.init.headers as Record<string, string> | undefined)?.authorization).toBe(
      "Bearer t0k",
    );
  });
});

describe("people and tracked items (ADR 0036)", () => {
  it("lists people, opens one, and lists tracked items", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(
        (url) =>
          url.includes("/tracked")
            ? Response.json({ items: [{ id: 4, title: "Sam has my jacket" }] })
            : Response.json({ people: [{ id: 1, name: "Priya" }], file: null }),
        seen,
      ),
    });
    expect((await client.people()).people.map((p) => p.name)).toEqual(["Priya"]);
    await client.person(1);
    expect((await client.tracked()).map((t) => t.title)).toEqual(["Sam has my jacket"]);
    await client.tracked("closed");
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/people",
      "GET http://enzo/people/1",
      "GET http://enzo/tracked?which=open",
      "GET http://enzo/tracked?which=closed",
    ]);
  });
});

describe("helpers (spec §9.5)", () => {
  it("lists them, stops one, and reads a chat's lines about them", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url) => {
        if (url.endsWith("/stop")) return Response.json({ stopped: true, helper: { id: 3 } });
        if (url.includes("/conversations/")) return Response.json([{ helper: 3, text: "Done." }]);
        return Response.json({ helpers: [{ id: 3, title: "Compare laptops" }] });
      }, seen),
    });
    expect((await client.helpers()).map((h) => h.title)).toEqual(["Compare laptops"]);
    expect((await client.stopHelper(3)).stopped).toBe(true);
    expect((await client.conversationHelpers("c 1")).map((n) => n.text)).toEqual(["Done."]);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/helpers",
      "POST http://enzo/helpers/3/stop",
      "GET http://enzo/conversations/c%201/helpers",
    ]);
  });
});

describe("workflows (spec §9.6)", () => {
  it("lists them, starts one, lists runs, shows one, stops one and reads a chat's lines", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url) => {
        if (url.includes("/conversations/")) return Response.json([{ run: 7, text: "Done." }]);
        if (url.endsWith("/workflows")) return Response.json({ workflows: [{ name: "w" }] });
        if (url.endsWith("/runs")) return Response.json({ id: 7, status: "running" });
        if (url.includes("/workflow-runs?")) return Response.json({ runs: [{ id: 7 }] });
        if (url.endsWith("/stop")) return Response.json({ stopped: true, run: { id: 7 } });
        return Response.json({ id: 7, step_runs: [] });
      }, seen),
    });
    expect((await client.workflows()).map((w) => w.name)).toEqual(["w"]);
    expect((await client.startWorkflow("compare products", { text: "a b" })).id).toBe(7);
    await client.startWorkflow("w", { inputs: { pages: ["a"] }, conversationId: "c1" });
    expect((await client.workflowRuns(5)).map((r) => r.id)).toEqual([7]);
    expect((await client.workflowRun(7)).step_runs).toEqual([]);
    expect((await client.stopWorkflowRun(7)).stopped).toBe(true);
    expect((await client.conversationWorkflows("c 1")).map((n) => n.text)).toEqual(["Done."]);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/workflows",
      "POST http://enzo/workflows/compare%20products/runs",
      "POST http://enzo/workflows/w/runs",
      "GET http://enzo/workflow-runs?limit=5",
      "GET http://enzo/workflow-runs/7",
      "POST http://enzo/workflow-runs/7/stop",
      "GET http://enzo/conversations/c%201/workflows",
    ]);
    expect(JSON.parse(String(seen[1]?.init.body))).toEqual({ text: "a b", conversation_id: null });
    expect(JSON.parse(String(seen[2]?.init.body))).toEqual({
      inputs: { pages: ["a"] },
      conversation_id: "c1",
    });
  });
});

describe("signed-in browsers (gap 13)", () => {
  it("lists them, ends one, and ends all but this one", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (init.method === "DELETE" && url.includes("keep_this"))
          return Response.json({ ended: 2 });
        if (init.method === "DELETE") return new Response(null, { status: 204 });
        return Response.json([{ id: "a1", browser: "Chrome", os: "macOS", this_browser: true }]);
      }, seen),
    });
    expect((await client.webSessions()).map((s) => s.browser)).toEqual(["Chrome"]);
    await client.endWebSession("b/2");
    expect(await client.endOtherWebSessions()).toBe(2);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/auth/web-sessions",
      "DELETE http://enzo/auth/web-sessions/b%2F2",
      "DELETE http://enzo/auth/web-sessions?keep_this=true",
    ]);
  });
});

describe("taking control of the browser (ADR 0111)", () => {
  it("takes control, reads a frame, sends input with the control id, and hands back", async () => {
    const seen: Seen[] = [];
    let handedBack = false;
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (init.method === "POST" && url.endsWith("/control"))
          return Response.json({ control: "k1", site: "shop.test", idle_s: 300, max_s: 1200 });
        if (url.includes("/frame")) return new Response(new Blob(["png"]), { status: 200 });
        if (url.endsWith("/input")) return new Response(null, { status: 204 });
        if (init.method === "DELETE") {
          const first = !handedBack;
          handedBack = true;
          return first
            ? new Response(null, { status: 204 })
            : Response.json({ detail: "nobody has control" }, { status: 404 });
        }
        return Response.json({ active: false, idle_s: 300, max_s: 1200 });
      }, seen),
    });
    const held = await client.takeBrowserControl("c/1");
    expect(held).toMatchObject({ control: "k1", site: "shop.test" });
    expect((await client.browserControlState("c/1")).active).toBe(false);
    expect(await (await client.browserControlFrame("c/1", "k1")).text()).toBe("png");
    await client.browserControlInput("c/1", "k1", { kind: "click", x: 10, y: 20 });
    expect(await client.handBackBrowser("c/1")).toBe(true);
    expect(await client.handBackBrowser("c/1")).toBe(false);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "POST http://enzo/conversations/c%2F1/browser/control",
      "GET http://enzo/conversations/c%2F1/browser/control",
      "GET http://enzo/conversations/c%2F1/browser/control/frame?control=k1",
      "POST http://enzo/conversations/c%2F1/browser/control/input",
      "DELETE http://enzo/conversations/c%2F1/browser/control",
      "DELETE http://enzo/conversations/c%2F1/browser/control",
    ]);
    expect(JSON.parse(String(seen[3]?.init.body))).toEqual({
      kind: "click",
      x: 10,
      y: 20,
      control: "k1",
    });
  });
});

describe("reminders (spec §9.3)", () => {
  it("lists and cancels them, and reads a chat's delivered ones", async () => {
    const seen: Seen[] = [];
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch((url, init) => {
        if (init.method === "DELETE") return new Response(null, { status: 204 });
        if (url.endsWith("/scheduled") && url.includes("/conversations/")) {
          return Response.json([{ text: "Tea", after: 2, late: false }]);
        }
        return Response.json({ scheduled: [{ id: 3, text: "Call mom" }] });
      }, seen),
    });
    expect((await client.scheduled()).map((r) => r.text)).toEqual(["Call mom"]);
    await client.cancelScheduled(3);
    expect((await client.conversationScheduled("c 1")).map((r) => r.text)).toEqual(["Tea"]);
    expect(seen.map((s) => `${s.init.method} ${s.url}`)).toEqual([
      "GET http://enzo/scheduled",
      "DELETE http://enzo/scheduled/3",
      "GET http://enzo/conversations/c%201/scheduled",
    ]);
  });

  it("streams live events, skipping kinds it does not know and broken data", async () => {
    const client = new GatewayClient({
      baseUrl: "http://enzo",
      fetch: fakeFetch(() =>
        sse(
          'event: something_new\ndata: {"x":1}\n\n' +
            "event: reminder\ndata: {not json\n\n" +
            'event: reminder\ndata: {"reminder":3,"text":"Call mom","words":"Call mom","late":false,"conversation_id":"c1","next":null}\n\n' +
            'event: task\ndata: {"task":5,"outcome":"reported","words":"Weather: sunny","chat_id":"t1","conversation_id":"c1","stopped":false}\n\n' +
            'event: helper\ndata: {"helper":2,"status":"done","words":"Helper #2 finished.","chat_id":"h2","conversation_id":"c1"}\n\n' +
            'event: workflow\ndata: {"run":4,"workflow":"compare-products","title":"Compare products","status":"done","words":"Done.","result":"A wins.","conversation_id":"c1"}\n\n' +
            'event: brief\ndata: {"brief":7,"run":9,"outcome":"reported","words":"Fri 4 Dec: 2 events.","text":"Fri 4 Dec: 2 events.","late":false,"due":"Fri 07:30","conversation_id":"c1"}\n\n',
        ),
      ),
    });
    const got = [];
    for await (const e of client.events()) got.push(e);
    expect(got).toEqual([
      {
        kind: "reminder",
        reminder: 3,
        text: "Call mom",
        words: "Call mom",
        late: false,
        conversation_id: "c1",
        next: null,
      },
      {
        kind: "task",
        task: 5,
        outcome: "reported",
        words: "Weather: sunny",
        chat_id: "t1",
        conversation_id: "c1",
        stopped: false,
      },
      {
        kind: "helper",
        helper: 2,
        status: "done",
        words: "Helper #2 finished.",
        chat_id: "h2",
        conversation_id: "c1",
      },
      {
        kind: "workflow",
        run: 4,
        workflow: "compare-products",
        title: "Compare products",
        status: "done",
        words: "Done.",
        result: "A wins.",
        conversation_id: "c1",
      },
      {
        kind: "brief",
        brief: 7,
        run: 9,
        outcome: "reported",
        words: "Fri 4 Dec: 2 events.",
        text: "Fri 4 Dec: 2 events.",
        late: false,
        due: "Fri 07:30",
        conversation_id: "c1",
      },
    ]);
  });
});

describe("messages sent while Enzo works (ADR 0117)", () => {
  const line = (respond: (url: string, init: RequestInit) => Response, seen: Seen[]) =>
    new GatewayClient({ baseUrl: "http://enzo", fetch: fakeFetch(respond, seen) });

  it("says when Enzo has a message, before any word of the reply", async () => {
    const heard: string[] = [];
    const client = line(() => sse('event: text\ndata: {"text":"hi"}\n\n'), []);
    for await (const e of client.send("c", "hello", { id: "m1" }, undefined, () =>
      heard.push("accepted"),
    ))
      heard.push(e.type);
    expect(heard).toEqual(["accepted", "text"]);
  });

  it("puts a message in the line and does not wait for its reply", async () => {
    const seen: Seen[] = [];
    let closed = false;
    const body = new ReadableStream({
      cancel: () => {
        closed = true;
      },
    });
    const client = line(() => new Response(body, { status: 200 }), seen);
    await client.queue("c", "and tea", { id: "m1", later: true, timezone: "UTC" });
    expect(seen[0]?.url).toBe("http://enzo/conversations/c/turns");
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({
      message: "and tea",
      id: "m1",
      later: true,
      timezone: "UTC",
    });
    expect(closed).toBe(true);
  });

  it("takes one back, or says that Enzo has it already", async () => {
    const seen: Seen[] = [];
    const taken = { id: "m1", text: "and tea", images: [], since: "", later: false };
    const client = line(
      (url) =>
        url.endsWith("m1")
          ? Response.json(taken)
          : Response.json({ detail: "Enzo has this message already." }, { status: 409 }),
      seen,
    );
    expect(await client.takeBack("c", "m1")).toEqual(taken);
    expect(await client.takeBack("c", "m2")).toBeNull();
    expect(seen[0]?.url).toBe("http://enzo/conversations/c/waiting/m1");
    expect(seen[0]?.init.method).toBe("DELETE");
  });

  it("follows a running reply from what it has read", async () => {
    const seen: Seen[] = [];
    const began =
      'event: began\ndata: {"turn":"t","messages":["m1"],"origin":"user","text":"hi","images":[]}\n\n';
    const joined = 'event: joined\ndata: {"message":"m2","turn":"t","text":"no","images":[]}\n\n';
    const client = line(() => sse(began + joined), seen);
    const events = [];
    for await (const e of client.live("c", 3)) events.push(e.type);
    expect(events).toEqual(["began", "joined"]);
    expect(seen[0]?.url).toBe("http://enzo/conversations/c/live?messages=3");
    expect(seen[0]?.init.method).toBe("GET");
  });
});
