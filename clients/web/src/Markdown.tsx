import { isCitation, placeCitations } from "@enzo/chat";
import { type ComponentProps, memo, type ReactNode, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * A reply's Markdown, rendered safely (#37). Model output is untrusted:
 * - raw HTML is never rendered (react-markdown shows it as text; nothing is parsed as HTML);
 * - links keep only http(s) and mailto addresses, and open in a new tab without an opener;
 * - images are not loaded (an address from a reply could track you): they become links;
 * - while a reply streams, only its last block is parsed again on each token.
 */
export function Markdown({ text }: { text: string }) {
  // Punctuation goes before a citation (spec §10.3), however the model wrote it.
  const blocks = splitBlocks(placeCitations(text));
  return (
    <div className="md">
      {blocks.map((block, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: blocks only ever grow at the end
        <Block key={i} source={block} />
      ))}
    </div>
  );
}

const Block = memo(function Block({ source }: { source: string }) {
  return (
    <ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS} urlTransform={safeUrl}>
      {source}
    </ReactMarkdown>
  );
});

const PLUGINS = [remarkGfm];

/** Only web and mail addresses survive; anything else (javascript:, data:, relative) is dropped. */
export function safeUrl(url: string): string {
  const value = url.trim();
  if (/^mailto:/i.test(value)) return value;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? value : "";
  } catch {
    return "";
  }
}

/**
 * Split Markdown into top-level blocks at blank lines outside code fences, so finished blocks keep
 * their rendering while the last one is still arriving.
 */
export function splitBlocks(text: string): string[] {
  const blocks: string[] = [];
  let current: string[] = [];
  let fence: string | null = null;
  for (const line of text.split("\n")) {
    const opener = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
    if (fence === null && opener) fence = opener;
    else if (fence !== null && opener?.startsWith(fence) && line.trim() === opener) fence = null;
    if (fence === null && line.trim() === "" && current.length > 0) {
      blocks.push(current.join("\n"));
      current = [];
    } else if (fence !== null || line.trim() !== "") {
      current.push(line);
    }
  }
  if (current.length > 0) blocks.push(current.join("\n"));
  return blocks;
}

function Link({ href, children }: ComponentProps<"a">) {
  if (!href) return <span className="md-unsafe-link">{children}</span>;
  // A citation (its words are its own site and page) is drawn small, as a source (§10.3).
  const cite = typeof children === "string" && isCitation(children, href);
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      {...(cite ? { className: "cite", title: href } : {})}
    >
      {children}
    </a>
  );
}

function Image({ src, alt }: ComponentProps<"img">) {
  const label = alt || "image";
  if (typeof src !== "string" || !src) return <span>{label}</span>;
  return (
    <a href={src} target="_blank" rel="noopener noreferrer">
      {label}
    </a>
  );
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const pre = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(pre.current?.textContent ?? "");
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // No clipboard (an insecure page or a denied permission): the code stays selectable.
    }
  };
  return (
    <div className="md-code">
      <button type="button" className="md-copy" onClick={() => void copy()}>
        {copied ? "Copied" : "Copy"}
      </button>
      <pre ref={pre}>{children}</pre>
    </div>
  );
}

function Table({ children }: { children?: ReactNode }) {
  return (
    <div className="md-table">
      <table>{children}</table>
    </div>
  );
}

const COMPONENTS: Components = {
  a: ({ node: _node, ...props }) => <Link {...props} />,
  img: ({ node: _node, ...props }) => <Image {...props} />,
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  table: ({ children }) => <Table>{children}</Table>,
};
