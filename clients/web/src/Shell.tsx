import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/** The three places (ADR 0100). Chat is Enzo's main chat, Projects every other chat. */
export type PlaceName = "home" | "chat" | "projects";

/** Where the URL hash says the app is: `#home`, `#chat`, `#projects`, `#projects/<id>`. An empty
 * or unknown hash is Chat. */
export interface Where {
  place: PlaceName;
  /** The project whose thread is open, in Projects. */
  id: string | null;
}

export function parseHash(hash: string): Where {
  const [place, ...rest] = hash.replace(/^#/, "").split("/");
  const id = rest.join("/");
  if (place === "projects") return { place, id: id ? decodeURIComponent(id) : null };
  return { place: place === "home" ? "home" : "chat", id: null };
}

/** The hash for a place, and for one project's thread. */
export const hashOf = (place: PlaceName, id?: string | null): string =>
  place === "projects" && id ? `projects/${encodeURIComponent(id)}` : place;

/** The URL hash, following Back and Forward; `go` adds a step to the history. */
export function useHash(): [string, (to: string) => void] {
  const [hash, setHash] = useState(() => window.location.hash.slice(1));
  useEffect(() => {
    const read = () => setHash(window.location.hash.slice(1));
    window.addEventListener("popstate", read);
    window.addEventListener("hashchange", read);
    return () => {
      window.removeEventListener("popstate", read);
      window.removeEventListener("hashchange", read);
    };
  }, []);
  const go = useCallback((to: string) => {
    if (window.location.hash.slice(1) !== to) window.history.pushState(null, "", `#${to}`);
    setHash(to);
  }, []);
  return [hash, go];
}

export type IconName =
  | "home"
  | "list"
  | "search"
  | "more"
  | "close"
  | "back"
  | "forward"
  | "plus"
  | "user"
  | "link"
  | "phone"
  | "spark"
  | "card"
  | "layers"
  | "moon"
  | "coin"
  | "image"
  | "code"
  | "sun"
  | "info"
  | "down"
  | "up"
  | "refresh"
  | "expand"
  | "clock"
  | "trash"
  | "screen";

/** 16px line icons, one stroke weight (ADR 0100). */
const PATHS: Record<IconName, ReactNode> = {
  home: <path d="M3 7.5 8 3l5 4.5V13H3z" />,
  list: <path d="M3 4.5h10M3 8h10M3 11.5h10" />,
  search: (
    <>
      <circle cx="7" cy="7" r="4" />
      <path d="m10 10 3 3" />
    </>
  ),
  more: (
    <>
      <circle cx="3.5" cy="8" r=".6" />
      <circle cx="8" cy="8" r=".6" />
      <circle cx="12.5" cy="8" r=".6" />
    </>
  ),
  close: <path d="m4 4 8 8M12 4l-8 8" />,
  down: <path d="m4 6 4 4 4-4" />,
  up: <path d="M8 13V3.5M4 7.5l4-4 4 4" />,
  refresh: <path d="M13 8a5 5 0 1 1-1.6-3.7M13 2.5v3h-3" />,
  expand: <path d="M9.5 2.5h4v4M13.5 2.5 9 7M6.5 13.5h-4v-4M2.5 13.5 7 9" />,
  clock: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M8 5v3l2 1.5" />
    </>
  ),
  trash: <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 8.5h5.6l.7-8.5" />,
  screen: (
    <>
      <rect x="2" y="3" width="12" height="8" rx="1.5" />
      <path d="M6 13.5h4M8 11v2.5" />
    </>
  ),
  back: <path d="m10 3-5 5 5 5" />,
  forward: <path d="m6 3 5 5-5 5" />,
  plus: <path d="M8 3v10M3 8h10" />,
  user: (
    <>
      <circle cx="8" cy="5.5" r="2.5" />
      <path d="M3 13c.6-2.4 2.4-3.5 5-3.5s4.4 1.1 5 3.5" />
    </>
  ),
  link: (
    <>
      <path d="M6.5 9.5a2.5 2.5 0 0 0 3.5 0l2-2A2.5 2.5 0 0 0 8.5 4l-.5.5" />
      <path d="M9.5 6.5a2.5 2.5 0 0 0-3.5 0l-2 2A2.5 2.5 0 0 0 7.5 12l.5-.5" />
    </>
  ),
  phone: (
    <>
      <rect x="4.5" y="2" width="7" height="12" rx="1.5" />
      <path d="M7 12h2" />
    </>
  ),
  spark: (
    <path d="M8 2.5c.4 3 1.5 4.1 5 5.5-3.5 1.4-4.6 2.5-5 5.5-.4-3-1.5-4.1-5-5.5 3.5-1.4 4.6-2.5 5-5.5z" />
  ),
  card: (
    <>
      <rect x="2" y="3.5" width="12" height="9" rx="1.5" />
      <path d="M5 7h3M5 9.5h5" />
    </>
  ),
  layers: (
    <>
      <path d="m8 2.5 6 3-6 3-6-3z" />
      <path d="m2 8.5 6 3 6-3" />
    </>
  ),
  moon: <path d="M12.5 9.5A5 5 0 0 1 6.5 3.5a5 5 0 1 0 6 6z" />,
  coin: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M8 5v6M6.2 6.5c0-.8.8-1.3 1.8-1.3s1.8.5 1.8 1.3S9 7.8 8 8s-1.8.7-1.8 1.5.8 1.3 1.8 1.3 1.8-.5 1.8-1.3" />
    </>
  ),
  image: (
    <>
      <rect x="2" y="3" width="12" height="10" rx="1.5" />
      <circle cx="5.5" cy="6.5" r="1" />
      <path d="m3 12 3.5-3.5L9 11l2-2 3 3" />
    </>
  ),
  code: <path d="m5.5 4.5-3.5 3.5 3.5 3.5M10.5 4.5l3.5 3.5-3.5 3.5" />,
  sun: (
    <>
      <circle cx="8" cy="8" r="2.5" />
      <path d="M8 2v1.5M8 12.5V14M2 8h1.5M12.5 8H14M3.8 3.8l1 1M11.2 11.2l1 1M3.8 12.2l1-1M11.2 4.8l1-1" />
    </>
  ),
  info: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M8 7.5V11M8 5.2v.1" />
    </>
  ),
};

export function Icon({ name }: { name: IconName }) {
  return (
    <svg
      className="icon"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}

/** A 6px dot: something new is there. */
const Dot = () => <span className="dot" aria-hidden="true" />;

/** "Home, 3 new": what a button with a dot says to a screen reader. */
const named = (label: string, news: number) => (news > 0 ? `${label}, ${news} new` : label);

/**
 * The dark pill behind the current tab of the capsule, measured from that tab so it can slide
 * from one tab to the next. Before it is measured (and in tests) the tab paints its own pill.
 */
function useThumb(place: PlaceName, wide: boolean) {
  const nav = useRef<HTMLElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; width: number } | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new tab or layout moves the pill
  useLayoutEffect(() => {
    const box = nav.current;
    if (!box) return;
    const measure = () => {
      const tab = box.querySelector<HTMLElement>('button[aria-current="page"]');
      const width = tab?.offsetWidth ?? 0;
      setAt(tab && width > 0 ? { left: tab.offsetLeft, top: tab.offsetTop, width } : null);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(box);
    return () => watch.disconnect();
  }, [place, wide]);
  return { nav, at };
}

/**
 * The controls that float over the sky, 16px from the window's edges: `⌂` (or `≡` in a project)
 * and the search button, the capsule of places and the avatar. On a wide window `⌂` opens and
 * closes the Home column and the capsule has two tabs; on a narrow one Home is a tab, and search
 * sits at the left.
 */
export function Controls({
  wide,
  where,
  homeOpen,
  news,
  update,
  initials,
  onHome,
  onFullHome,
  onPlace,
  onProjects,
  onSearch,
  onSettings,
}: {
  wide: boolean;
  where: Where;
  homeOpen: boolean;
  /** How much is new in the feed. */
  news: number;
  /** An update is out. */
  update: boolean;
  initials: string;
  /** `⌂` on a wide window: opens or closes the Home column. */
  onHome: () => void;
  /** Beside an open Home column: Home takes the whole window. */
  onFullHome?: () => void;
  onPlace: (place: PlaceName) => void;
  /** `≡`: back to the list of projects. */
  onProjects: () => void;
  onSearch: () => void;
  onSettings: () => void;
}) {
  const inThread = where.place === "projects" && where.id !== null;
  const places: PlaceName[] = wide ? ["chat", "projects"] : ["home", "chat", "projects"];
  const thumb = useThumb(where.place, wide);
  const search = (
    <button type="button" className="round" aria-label="Search" onClick={onSearch}>
      <Icon name="search" />
    </button>
  );
  return (
    <>
      <div className="controls start">
        {wide ? (
          inThread ? (
            <button type="button" className="round" aria-label="All projects" onClick={onProjects}>
              <Icon name="list" />
            </button>
          ) : (
            <button
              type="button"
              className={homeOpen ? "round solid" : "round"}
              aria-label={named("Home", news)}
              aria-pressed={homeOpen}
              onClick={onHome}
            >
              <Icon name="home" />
              {news > 0 && !homeOpen && <Dot />}
            </button>
          )
        ) : (
          search
        )}
        {wide && !inThread && homeOpen && onFullHome && (
          <button
            type="button"
            className="round"
            aria-label="Show Home full window"
            title="Show Home full window"
            onClick={onFullHome}
          >
            <Icon name="expand" />
          </button>
        )}
      </div>
      <nav
        ref={thumb.nav}
        className={thumb.at ? "capsule has-thumb" : "capsule"}
        aria-label="Places"
      >
        {thumb.at && (
          <span
            className="capsule-thumb"
            aria-hidden="true"
            style={{ left: thumb.at.left, top: thumb.at.top, width: thumb.at.width }}
          />
        )}
        {places.map((p) => (
          <button
            key={p}
            type="button"
            aria-current={where.place === p ? "page" : undefined}
            aria-label={p === "home" ? named("Home", news) : undefined}
            onClick={() => (p === "projects" && where.place === p ? onProjects() : onPlace(p))}
          >
            {p === "home" ? "Home" : p === "chat" ? "Chat" : "Projects"}
            {p === "home" && news > 0 && <Dot />}
          </button>
        ))}
      </nav>
      <div className="controls end">
        {wide && search}
        <button
          type="button"
          className="avatar-button"
          aria-label={update ? "Settings, update available" : "Settings"}
          onClick={onSettings}
        >
          {initials}
          {update && <Dot />}
        </button>
      </div>
    </>
  );
}

/** "Thu", "17 Dec" and "21:51": what the left side shows while the Home column is closed. */
export function clockLines(now: Date): [string, string, string] {
  return [
    now.toLocaleDateString("en-GB", { weekday: "short" }),
    now.toLocaleDateString("en-GB", { day: "numeric", month: "short" }),
    now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false }),
  ];
}

/** Milliseconds until the next minute starts. */
export const toNextMinute = (now: Date): number =>
  60_000 - (now.getSeconds() * 1000 + now.getMilliseconds());

/** The large clock, on three lines. It turns over when the minute does, never up to a minute
 * late. */
export function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setTimeout(() => setNow(new Date()), toNextMinute(now));
    return () => clearTimeout(timer);
  }, [now]);
  const [day, date, time] = clockLines(now);
  return (
    <p className="clock" role="timer" aria-label="Time and date">
      <span>{day}</span>
      <span>{date}</span>
      <span>{time}</span>
    </p>
  );
}

/** While the gateway does not answer: it is asked again every few seconds. */
export const UNREACHED =
  "Can't reach Enzo right now. This page keeps trying. If it stays this way, open Enzo again on your computer.";
