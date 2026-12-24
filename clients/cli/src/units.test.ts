import { describe, expect, it } from "bun:test";
import { draftText } from "@enzo/chat";
import { lastCodeBlock } from "./clipboard.ts";
import { COMMAND_LIST, echoOf } from "./commands.ts";
import { accountName, suggest } from "./complete.ts";
import { linksOutOfTables, urlsOnTheirOwnLines } from "./links.ts";
import { normalize, shouldCollapse, tagFor } from "./paste.ts";
import { BRAINS, CONNECTIONS } from "./testing.tsx";

const sources = { connections: CONNECTIONS, brains: BRAINS };

describe("completion (#34)", () => {
  it("lists commands for /, and only matching ones as you type", () => {
    expect(suggest("/", sources).map((s) => s.label)).toEqual(COMMAND_LIST.map((c) => c.usage));
    expect(suggest("/LO", sources).map((s) => s.value)).toEqual([
      "/login ",
      "/logout ",
      "/logins ",
    ]);
    expect(suggest("/new", sources)).toEqual([
      expect.objectContaining({ value: "/new", complete: true }),
    ]);
    expect(suggest("/zz", sources)).toEqual([]);
  });

  it("never pops up for a message, or past the argument", () => {
    expect(suggest("hello /login", sources)).toEqual([]);
    expect(suggest("/login\nmore", sources)).toEqual([]);
    expect(suggest("/login xai extra", sources)).toEqual([]);
    expect(suggest("/help me", sources)).toEqual([]);
  });

  it("completes each command's argument from what is really there", () => {
    expect(suggest("/login ", sources).map((s) => s.label)).toEqual([
      "chatgpt",
      "anthropic",
      "xai",
    ]);
    expect(suggest("/logout ", sources).map((s) => s.label)).toEqual(["anthropic"]); // connected only
    expect(suggest("/check a", sources).map((s) => s.value)).toEqual(["/check anthropic"]);
    expect(suggest("/model ", sources).map((s) => s.label)).toEqual([
      "auto",
      "fast",
      "balanced",
      "powerful",
      "claude-sonnet",
      "grok",
    ]);
    expect(suggest("/model g", sources)[0]?.description).toContain("needs /login xai");
    expect(suggest("/details ", sources).map((s) => s.value)).toEqual([
      "/details on",
      "/details off",
    ]);
    expect(suggest("/copy c", sources).every((s) => s.complete)).toBe(true);
  });
});

describe("pastes (#35)", () => {
  it("collapses long pastes and puts every one back when sending", () => {
    expect(shouldCollapse("one line")).toBe(false);
    expect(shouldCollapse("a\nb")).toBe(false);
    expect(shouldCollapse("a\nb\nc")).toBe(true);
    expect(shouldCollapse("x".repeat(800))).toBe(true);
    const first = { tag: tagFor("a\nb\nc", []), text: "a\nb\nc" };
    const second = { tag: tagFor("x".repeat(900), [first]), text: "x".repeat(900) };
    expect([first.tag, second.tag]).toEqual(["[Pasted 3 lines]", "[Pasted 900 characters #2]"]);
    expect(
      draftText({
        text: `see ${first.tag} and ${second.tag}`,
        chosen: [],
        images: [],
        pastes: [
          { ...first, at: 4 },
          { ...second, at: 9 + first.tag.length },
        ],
      }),
    ).toBe(`see a\nb\nc and ${"x".repeat(900)}`);
  });

  it("a pasted text that contains a tag is never expanded again", () => {
    const tricky = { tag: "[Pasted 3 lines]", text: "[Pasted 3 lines #2]\nb\nc" };
    expect(
      draftText({
        text: `${tricky.tag} and a literal ${tricky.tag}`,
        chosen: [],
        images: [],
        pastes: [{ ...tricky, at: 0 }],
      }),
    ).toBe("[Pasted 3 lines #2]\nb\nc and a literal [Pasted 3 lines]");
  });

  it("terminal line breaks become plain ones", () => {
    expect(normalize("a\r\nb\rc\nd")).toBe("a\nb\nc\nd");
  });
});

describe("copying the last code block", () => {
  it("takes the last fenced block, with backticks or tildes", () => {
    expect(lastCodeBlock("x\n```ts\nconst a = 1;\n```\ny\n~~~\nls\n~~~\n")).toBe("ls");
    expect(lastCodeBlock("```\none\ntwo\n```")).toBe("one\ntwo");
    expect(lastCodeBlock("no code")).toBeNull();
  });
});

describe("a command's echo never shows a key", () => {
  it("shows the arguments a command takes, and only the name otherwise", () => {
    expect(echoOf("/model claude-sonnet")).toBe("/model claude-sonnet");
    expect(echoOf("/login chatgpt new")).toBe("/login chatgpt new");
    expect(echoOf("/login github token")).toBe("/login github token");
    expect(echoOf("/login github ghp-secret")).toBe("/login");
    expect(echoOf("/login xai sk-secret-value")).toBe("/login");
    expect(echoOf("/models extra words")).toBe("/models");
    expect(echoOf(`/${"k".repeat(60)}`)).toHaveLength(30); // unknown: cut short
  });
});

describe("long links (#56)", () => {
  const url = "https://example.com/a/very/long/path/to-an-article";
  const link = { url };
  const span = (text: string, linked = false) => ({
    text,
    code: false,
    ...(linked ? { link } : {}),
  });
  const shown = (spans: ReturnType<typeof span>[]) =>
    urlsOnTheirOwnLines(spans)
      .map((s) => s.text)
      .join("");

  it("puts a long address on a line of its own, keeping the words around it", () => {
    expect(shown([span("Read "), span(url, true), span(" today.")])).toBe(`Read\n${url}\ntoday.`);
    expect(shown([span(url, true), span(" first")])).toBe(`${url}\nfirst`);
    expect(shown([span("last: "), span(url, true)])).toBe(`last:\n${url}`);
    expect(shown([span("Read "), span(url, true), span(" now "), span("please")])).toBe(
      `Read\n${url}\nnow please`,
    );
  });

  it("keeps a titled link's title and drops the brackets around its address", () => {
    const titled = [span("See "), span("Ars", true), span(" "), span("(", true), span(url, true)];
    expect(shown([...titled, span(")", true), span(" now")])).toBe(`See Ars\n${url}\nnow`);
  });

  it("leaves short links, links in text and table cells alone", () => {
    const short = { url: "https://x.ai" };
    const spans = [span("at "), { text: "https://x.ai", code: false, link: short }, span(" ok")];
    expect(urlsOnTheirOwnLines(spans)).toEqual(spans);
    const titled = [span("the "), span("docs", true), span(" page")];
    expect(urlsOnTheirOwnLines(titled)).toEqual(titled);
    const cell = [span("Read "), span(url, true)];
    expect(urlsOnTheirOwnLines(cell, { tableCell: true })).toEqual(cell);
  });
});

describe("long links in tables (#93)", () => {
  const hp = "https://www.hp.com/us-en/shop/pdp/hp-envy-x360-2-in-1-laptop-14";
  const dell = "https://www.dell.com/en-us/shop/laptops/xps-13/spd/xps-13-9350-laptop";

  it("numbers them in the row and lists each whole address under the table", () => {
    const md = [
      "Here is the comparison:",
      "",
      "| Laptop | Price | Link |",
      "|---|---|---|",
      `| HP Envy | $899 | [hp.com/us-en](${hp}) |`,
      `| Dell XPS | $999 | ${dell} |`,
      "",
      "HP is cheaper.",
    ].join("\n");
    expect(linksOutOfTables(md)).toBe(
      [
        "Here is the comparison:",
        "",
        "| Laptop | Price | Link |",
        "|---|---|---|",
        "| HP Envy | $899 | hp.com/us-en [1] |",
        "| Dell XPS | $999 | [2] |",
        "",
        `1. ${hp}`,
        `2. ${dell}`,
        "",
        "",
        "HP is cheaper.",
      ].join("\n"),
    );
  });

  it("keeps parentheses that belong to an address", () => {
    const wiki = "https://en.wikipedia.org/wiki/ThinkPad_X1_(series)_laptops";
    const md = `| X1 | [Wikipedia](${wiki}) | ${wiki} |`;
    expect(linksOutOfTables(md)).toBe(
      ["| X1 | Wikipedia [1] | [2] |", "", `1. ${wiki}`, `2. ${wiki}`, ""].join("\n"),
    );
  });

  it("leaves code spans and ~~~ fences byte for byte", () => {
    const md = [`| fetch | \`curl ${hp}\` |`, "~~~text", `| code | ${hp} |`, "~~~"].join("\n");
    expect(linksOutOfTables(md)).toBe(md);
  });

  it("numbers a link whose title is code, next to a code span it leaves alone", () => {
    const md = `| hook | [\`useEffect\`](${hp}) | \`curl ${dell}\` |`;
    expect(linksOutOfTables(md)).toBe(
      [`| hook | \`useEffect\` [1] | \`curl ${dell}\` |`, "", `1. ${hp}`, ""].join("\n"),
    );
  });

  it("lists the address of an angle link and of a link written <…> with escapes", () => {
    // The forms deep research writes (ADR 0066): an autolink, and a destination with "&" escaped.
    const query = "https://example.com/docs/downloads?v=2026&os=mac";
    const md = `| docs | <${hp}> | [docs](<${query.replace("&", "\\&")}>) |`;
    expect(linksOutOfTables(md)).toBe(
      ["| docs | [1] | docs [2] |", "", `1. ${hp}`, `2. ${query}`, ""].join("\n"),
    );
  });

  it("leaves short links, links outside tables and code alone", () => {
    const md = [
      `See ${hp} and [docs](${dell}).`,
      "| a | [x](https://x.ai) |",
      "```",
      `| code | ${hp} |`,
      "```",
    ].join("\n");
    expect(linksOutOfTables(md)).toBe(md);
  });
});

describe("account names in the sidebar", () => {
  it("names how an account is connected", () => {
    const [first] = CONNECTIONS;
    if (!first) throw new Error("no fake connections");
    const key = { ...first, provider: "xai", connected: true, method: "api_key" };
    expect(accountName(key)).toBe("xai · API key");
    const gh = {
      ...first,
      provider: "github",
      connected: true,
      method: "github",
      label: "octocat",
    };
    expect(accountName(gh)).toBe("GitHub (octocat)");

    const ghFallback = { ...first, provider: "github", connected: false, methods: ["api_key"] };
    expect(
      suggest("/login g", { connections: [ghFallback], brains: BRAINS }).map((s) => s.label),
    ).toEqual(["github"]);
    const ghOAuth = { ...ghFallback, methods: ["github", "api_key"] };
    expect(suggest("/login g", { connections: [ghOAuth], brains: BRAINS })).toEqual([
      expect.objectContaining({
        label: "github",
        description: "sign in with GitHub in your browser",
      }),
      expect.objectContaining({
        label: "github token",
        description: "paste a personal access token instead",
      }),
    ]);
    // Where one click works, a code is the other way; elsewhere /login github shows one already.
    const oneClick = { ...ghOAuth, one_click: true };
    expect(
      suggest("/login g", { connections: [oneClick], brains: BRAINS }).map((x) => x.label),
    ).toEqual(["github", "github code", "github token"]);
  });
});
