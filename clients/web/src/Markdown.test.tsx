import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import ReactMarkdown from "react-markdown";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Markdown, safeUrl, splitBlocks } from "./Markdown.tsx";

// The real renderer, counted: streaming must not parse finished blocks again on every token.
vi.mock("react-markdown", async (load) => {
  const real = await load<typeof import("react-markdown")>();
  return { ...real, default: vi.fn(real.default) };
});

afterEach(cleanup);

function html(text: string): HTMLElement {
  const { container } = render(<Markdown text={text} />);
  return container;
}

describe("replies render as Markdown (#37)", () => {
  it("renders bold, italics, links, lists, inline code and headings", () => {
    const c = html(
      [
        "## Today",
        "",
        "**Anatomy is the study of the body's structure.** It is *old*.",
        "",
        "- one with `code`",
        "- two",
        "",
        "1. first",
        "2. second",
        "",
        "See [BBC News](https://www.bbc.com/news) or mail <mailto:ada@example.com>.",
      ].join("\n"),
    );
    expect(c.querySelector("h2")?.textContent).toBe("Today");
    expect(c.querySelector("strong")?.textContent).toBe(
      "Anatomy is the study of the body's structure.",
    );
    expect(c.querySelector("em")?.textContent).toBe("old");
    expect([...c.querySelectorAll("ul > li")].map((li) => li.textContent)).toEqual([
      "one with code",
      "two",
    ]);
    expect(c.querySelectorAll("ol > li")).toHaveLength(2);
    expect(c.querySelector("li code")?.textContent).toBe("code");
    expect(c.textContent).not.toContain("**");
    const link = screen.getByRole("link", { name: "BBC News" });
    expect(link.getAttribute("href")).toBe("https://www.bbc.com/news");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByRole("link", { name: "mailto:ada@example.com" })).toBeTruthy();
  });

  it("renders tables and fenced code with a copy button", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const c = html(
      [
        "| Store | Price |",
        "| --- | --- |",
        "| A | $10 |",
        "| B | $12 |",
        "",
        "```python",
        "print('hi')",
        "",
        "print('bye')",
        "```",
      ].join("\n"),
    );
    expect([...c.querySelectorAll("th")].map((th) => th.textContent)).toEqual(["Store", "Price"]);
    expect(c.querySelectorAll("tbody tr")).toHaveLength(2);
    expect(c.querySelector("pre code")?.className).toBe("language-python");
    expect(c.querySelector("pre")?.textContent).toBe("print('hi')\n\nprint('bye')\n");
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("print('hi')\n\nprint('bye')\n"));
    await screen.findByRole("button", { name: "Copied" });
  });

  it("never runs or renders HTML from the model", () => {
    const onerror = vi.fn();
    (globalThis as { pwned?: () => void }).pwned = onerror;
    const c = html(
      [
        "<script>pwned()</script>",
        "",
        '<img src="x" onerror="pwned()">',
        "",
        'Click <a href="javascript:pwned()">here</a> or [this](javascript:pwned()) or',
        "[that](JaVaScRiPt:pwned()) or [data](data:text/html,<script>pwned()</script>).",
        "",
        "![tracker](https://evil.example/pixel.png)",
      ].join("\n"),
    );
    expect(c.querySelector("script")).toBeNull();
    expect(c.querySelector("img")).toBeNull(); // not even a remote image: it could track the user
    expect(c.querySelector("[onerror]")).toBeNull();
    for (const a of c.querySelectorAll("a")) {
      expect(a.getAttribute("href")).toMatch(/^https:\/\//);
    }
    expect(c.textContent).toContain("<script>pwned()</script>"); // shown as text, inert
    expect(screen.getByText("this").tagName).toBe("SPAN"); // the words stay, the link goes
    expect(screen.getByRole("link", { name: "tracker" }).getAttribute("href")).toBe(
      "https://evil.example/pixel.png",
    );
    expect(onerror).not.toHaveBeenCalled();
  });

  it("renders partial Markdown while a reply streams, re-parsing only the last block", () => {
    const full = "First **done** paragraph.\n\n- a\n- b\n\n```js\nconst x = 1;\n```\n\nEnd.";
    vi.mocked(ReactMarkdown).mockClear();
    const { container, rerender } = render(<Markdown text={full.slice(0, 5)} />);
    const seen: Element[] = [];
    for (let n = 6; n <= full.length; n++) {
      rerender(<Markdown text={full.slice(0, n)} />);
      const first = container.querySelector(".md > p");
      if (first && n > 30) seen.push(first);
    }
    // The finished first paragraph is the same DOM node throughout: it was not rebuilt.
    expect(new Set(seen).size).toBe(1);
    // One parse per token (the last block), not one per block per token.
    const parses = vi.mocked(ReactMarkdown).mock.calls.length;
    expect(parses).toBeLessThan(full.length + 10);
    expect(container.querySelector("strong")?.textContent).toBe("done");
    expect(container.querySelector("pre code")?.textContent).toBe("const x = 1;\n");
    // A half-open code fence mid-stream renders as code, not as broken text.
    rerender(<Markdown text={"Look:\n\n```js\nconst y"} />);
    expect(container.querySelector("pre code")?.textContent).toContain("const y");
  });
});

describe("safeUrl and splitBlocks", () => {
  it("keeps only web and mail addresses", () => {
    expect(safeUrl("https://a.example/x?y=1")).toBe("https://a.example/x?y=1");
    expect(safeUrl("http://a.example")).toBe("http://a.example");
    expect(safeUrl("mailto:ada@example.com")).toBe("mailto:ada@example.com");
    for (const bad of [
      "javascript:alert(1)",
      " javascript:alert(1)",
      "javascript:alert('mailto:x')",
      "data:text/html,x",
      "vbscript:x",
      "file:///etc/passwd",
      "/connections",
      "//evil.example",
    ]) {
      expect(safeUrl(bad)).toBe("");
    }
  });

  it("splits at blank lines outside code fences", () => {
    expect(splitBlocks("a\nb\n\n\nc")).toEqual(["a\nb", "c"]);
    expect(splitBlocks("x\n\n```\n1\n\n2\n```\n\ny")).toEqual(["x", "```\n1\n\n2\n```", "y"]);
    expect(splitBlocks("~~~~\n```\n\n~~~~\nz")).toEqual(["~~~~\n```\n\n~~~~\nz"]);
  });
});
