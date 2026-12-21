import { afterAll, describe, expect, it, mock } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { ImageRenderable } from "@opentui/core";
import { imageProtocol, imageRows, imageSized, placeholder } from "./terminalImages.ts";
import {
  done,
  enter,
  events,
  fakeClient,
  paste,
  press,
  type Screen,
  screen,
  sender,
  settle,
  type,
  until,
} from "./testing.tsx";

/** A real 2x2 PNG, so the renderer can decode it. */
const PNG = Uint8Array.from(
  atob(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP4z8AARAwQCgAf7gP9i18U1AAAAABJRU5ErkJggg==",
  ),
  (c) => c.charCodeAt(0),
);
const dir = mkdtempSync(join(tmpdir(), "enzo-terminal-images-"));
const shot = join(dir, "shot.png");
writeFileSync(shot, PNG);
afterAll(() => rmSync(dir, { recursive: true, force: true }));

/** The renderer's image nodes on screen (the scrolling transcript keeps its rows in `content`). */
function imageNodes(s: Screen): ImageRenderable[] {
  type Node = { getChildren(): Node[]; content?: Node };
  const found = new Set<ImageRenderable>();
  const walk = (node: Node) => {
    if (typeof node.getChildren !== "function") return;
    if (node.constructor.name.startsWith("ImageRenderable")) found.add(node as never);
    for (const child of [...node.getChildren(), ...(node.content ? [node.content] : [])])
      walk(child);
  };
  walk(s.renderer.root as never);
  return [...found];
}

describe("which image protocol the terminal speaks", () => {
  it("is off when nothing says otherwise", () => {
    expect(imageProtocol({})).toBe("off");
    expect(imageProtocol({ TERM: "xterm-256color", TERM_PROGRAM: "Apple_Terminal" })).toBe("off");
  });

  it("knows Kitty, Ghostty and WezTerm (the Kitty protocol) and iTerm2 (sixel) from the environment", () => {
    expect(imageProtocol({ TERM: "xterm-kitty" })).toBe("kitty");
    expect(imageProtocol({ KITTY_WINDOW_ID: "3" })).toBe("kitty");
    expect(imageProtocol({ TERM_PROGRAM: "ghostty" })).toBe("kitty");
    expect(imageProtocol({ TERM_PROGRAM: "WezTerm" })).toBe("kitty");
    expect(imageProtocol({ TERM_PROGRAM: "iTerm.app" })).toBe("sixel");
    expect(imageProtocol({ LC_TERMINAL: "iTerm2" })).toBe("sixel");
  });

  it("is off inside tmux or screen, which swallow image sequences", () => {
    expect(imageProtocol({ TERM_PROGRAM: "ghostty", TMUX: "/tmp/tmux-0/default,1,0" })).toBe("off");
    expect(imageProtocol({ KITTY_WINDOW_ID: "3", STY: "1.pts" })).toBe("off");
  });

  it("obeys ENZO_IMAGES over everything else, and ignores what it does not know", () => {
    expect(imageProtocol({ ENZO_IMAGES: "off", TERM: "xterm-kitty" })).toBe("off");
    expect(imageProtocol({ ENZO_IMAGES: "kitty", TMUX: "x" })).toBe("kitty");
    expect(imageProtocol({ ENZO_IMAGES: "iterm" })).toBe("sixel");
    expect(imageProtocol({ ENZO_IMAGES: "sixel" })).toBe("sixel");
    expect(imageProtocol({ ENZO_IMAGES: "KITTY" })).toBe("kitty");
    expect(imageProtocol({ ENZO_IMAGES: "bogus", TERM: "xterm-kitty" })).toBe("kitty");
    expect(imageProtocol({ ENZO_IMAGES: "bogus" })).toBe("off");
  });
});

describe("how big an image is shown", () => {
  it("fits the width and keeps the shape (a cell is twice as tall as wide)", () => {
    expect(imageRows(40, 1000, 500, 20)).toBe(10);
    expect(imageRows(40, 500, 1000, 40)).toBe(40);
    expect(imageRows(40, 1000, 1000, 100)).toBe(20);
  });

  it("is never taller than the cap, and always at least one row", () => {
    expect(imageRows(80, 100, 4000, 12)).toBe(12);
    expect(imageRows(80, 4000, 1, 12)).toBe(1);
  });

  it("is shown only when the file is within the size cap", () => {
    expect(imageSized(1024)).toBe(true);
    expect(imageSized(20 * 1024 * 1024)).toBe(true);
    expect(imageSized(20 * 1024 * 1024 + 1)).toBe(false);
  });

  it("names the file in its placeholder", () => {
    expect(placeholder("/home/a/shot.png")).toBe("[image: /home/a/shot.png]");
    expect(placeholder(undefined)).toBe("[image]");
  });
});

describe("images in the transcript", () => {
  async function attach(s: Screen) {
    await paste(s, shot);
    await until(s, "▣ [Image 1]");
    await type(s, "what is this?");
    await press(s, "RETURN");
  }

  it("shows an image the user attached inline where the terminal supports it", async () => {
    const client = fakeClient({ send: sender(() => events(done({ text: "A dot." }))) });
    await using s = await screen(client, { images: "kitty" });
    await attach(s);
    await until(s, "A dot.");
    const nodes = imageNodes(s);
    expect(nodes).toHaveLength(1);
    expect(nodes[0]?.protocol).toBe("kitty");
    const frame = await until(s, "[Image 1] what is this?");
    expect(frame).not.toContain("[image:");
  });

  it("uses the sixel protocol on iTerm2, through the renderer too", async () => {
    const client = fakeClient({ send: sender(() => events(done({ text: "A dot." }))) });
    await using s = await screen(client, { images: "sixel" });
    await attach(s);
    await until(s, "A dot.");
    expect(imageNodes(s).map((n) => n.protocol)).toEqual(["sixel"]);
  });

  it("never draws an image in a terminal that does not support them, and says where it is", async () => {
    const client = fakeClient({ send: sender(() => events(done({ text: "A dot." }))) });
    await using s = await screen(client, { images: "off", width: Math.max(90, shot.length + 24) });
    await attach(s);
    const frame = await until(s, "A dot.");
    expect(imageNodes(s)).toHaveLength(0);
    expect(frame).toContain(`[image: ${shot}]`);
    expect(frame).toContain("[Image 1] what is this?");
  });

  it("falls back to the file's name when the image cannot be decoded", async () => {
    const broken = join(dir, "broken.png");
    writeFileSync(broken, new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]));
    const client = fakeClient({ send: sender(() => events(done({ text: "A dot." }))) });
    await using s = await screen(client, {
      images: "kitty",
      width: Math.max(90, broken.length + 24),
    });
    await paste(s, broken);
    await until(s, "▣ [Image 1]");
    await press(s, "RETURN");
    await until(s, "A dot.");
    const frame = await settle(s, 150);
    expect(frame).toContain(`[image: ${broken}]`);
    expect(imageNodes(s)).toHaveLength(0);
  });

  const oldChat = async () => [
    {
      role: "user" as const,
      parts: [
        { type: "text" as const, text: "look" },
        { type: "image" as const, id: "img_aaaaaaaaaaaaaaaa" },
      ],
    },
  ];

  it("keeps the plain placeholder for an old chat's image the gateway no longer has", async () => {
    const { memory } = await import("./testing.tsx");
    const image = mock(async (_id: string): Promise<Blob> => {
      throw new Error("No image with that id.");
    });
    await using s = await screen(fakeClient({ messages: oldChat, image }), {
      memory: memory("c1"),
      start: "last",
      ready: "",
      images: "kitty",
    });
    const frame = await until(s, "look");
    await settle(s, 100);
    expect(image).toHaveBeenCalledWith("img_aaaaaaaaaaaaaaaa");
    expect(frame).toContain("[image]");
    expect(frame).not.toContain("[image:");
    expect(imageNodes(s)).toHaveLength(0);
  });

  it("draws an old chat's image, fetched by its id, and fetches nothing when images are off", async () => {
    const { memory } = await import("./testing.tsx");
    const image = mock(async (_id: string) => new Blob([PNG]));
    await using on = await screen(fakeClient({ messages: oldChat, image }), {
      memory: memory("c1"),
      start: "last",
      ready: "",
      images: "kitty",
    });
    await until(on, "look");
    await settle(on, 150);
    expect(image).toHaveBeenCalledWith("img_aaaaaaaaaaaaaaaa");
    expect(imageNodes(on)).toHaveLength(1);

    const imageOff = mock(async (_id: string) => new Blob([PNG]));
    await using off = await screen(fakeClient({ messages: oldChat, image: imageOff }), {
      memory: memory("c1"),
      start: "last",
      ready: "",
      images: "off",
    });
    expect(await until(off, "look")).toContain("[image]");
    await settle(off, 100);
    expect(imageOff).not.toHaveBeenCalled();
    expect(imageNodes(off)).toHaveLength(0);
  });

  it("shows an image Enzo made, fetched from the Enzo folder, and says where it is when off", async () => {
    const made = {
      path: "pictures/dot.png",
      name: "dot.png",
      location: "~/Enzo/pictures/dot.png",
      bytes: PNG.length,
      media_type: "image/png",
    };
    const file = mock(async () => new Blob([PNG]));
    const make = () => sender(() => events(done({ text: "Made it.", files: [made] })));

    await using on = await screen(fakeClient({ send: make(), file }), { images: "kitty" });
    await enter(on, "draw a dot");
    await until(on, "Made it.");
    await settle(on, 150);
    expect(file).toHaveBeenCalledWith("pictures/dot.png");
    expect(imageNodes(on)).toHaveLength(1);

    const fileOff = mock(async () => new Blob([PNG]));
    await using off = await screen(fakeClient({ send: make(), file: fileOff }), { images: "off" });
    await enter(off, "draw a dot");
    const frame = await until(off, "~/Enzo/pictures/dot.png");
    expect(imageNodes(off)).toHaveLength(0);
    expect(fileOff).not.toHaveBeenCalled();
    expect(frame).toContain("dot.png");
  });

  it("does not fetch an image over the size cap", async () => {
    const made = {
      path: "pictures/huge.png",
      name: "huge.png",
      location: "~/Enzo/pictures/huge.png",
      bytes: 21 * 1024 * 1024,
      media_type: "image/png",
    };
    const file = mock(async () => new Blob([PNG]));
    const send = sender(() => events(done({ text: "Made it.", files: [made] })));
    await using s = await screen(fakeClient({ send, file }), { images: "kitty" });
    await enter(s, "draw");
    await until(s, "~/Enzo/pictures/huge.png");
    await settle(s, 100);
    expect(file).not.toHaveBeenCalled();
    expect(imageNodes(s)).toHaveLength(0);
  });
});
