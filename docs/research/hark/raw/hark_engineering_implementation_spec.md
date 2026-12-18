# Hark End-to-End Engineering & Backend Implementation Specification

> **Document Role:** This is the buildable systems, protocol, shader, component-SDK, CSS-math, and backend-engineering companion to [hark_ui_ux_architecture_blueprint.md](hark_ui_ux_architecture_blueprint.md) and [hark_font_pairing_playground.html](hark_font_pairing_playground.html).
> * **Sections 0–7** define **locked architectural decisions, phased build order, and verbatim production contracts** (all `21` Patch ops, `17` `Tw` schemas, Binary WebP LiveView, `PanelKit`, squircle clip math, 32-stop mask, WebGL GLSL sky & Liquid Glass shaders, REST/tRPC/SSE routes).
> * **Sections 8–12** provide **concrete, buildable backend engineering designs** (PostgreSQL DDL, Redis SSE fan-out, L7 detokenizing proxy, Panel compiler, proactivity/cron workers, `$0` dev -> prod adapters, and sky shader).

---

## 0. Coding-Agent Handoff: Locked Decisions & Phased Implementation Order

> **CRITICAL FOR CODING AGENTS (Existing Repo Integration):** Do **not** throw away the user's existing LLM orchestrator, database, or auth session if already working. Wrap the existing backend into the SSE Patch / REST contracts below and rebuild the frontend UI layer in strict phases.

### 0.1 Locked Product & Dev-Stack Decisions

| Decision Area | Locked Choice (`Dev / MVP` -> `Prod`) | Non-Negotiable Rule |
| :--- | :--- | :--- |
| **Themes** | **Both `.theme-dark` (Night) & `.theme-light` (Day/Sunset) + `Auto`** | Implement full dual-theme CSS variables (`Ddt43pZC.css`) + `uNight` WebGL sky swap; no dark-only shortcuts. |
| **Typography** | **Default `signature` (`Newsreader` 500/300i + `Inter` + `JetBrains Mono`)** + lazy-loaded switcher (`editorial`, `crisp_tech`, `apple_native`) | Preload **only `signature`** on boot (~60–80 KB). Lazy-load other presets via `--font-editorial` / `--font-ui` / `--font-mono` when selected in Settings (`users.font_preset`). Note `Inter` (`signature`) and `Geist` (`crisp_tech`) overlap heavily—keep `crisp_tech` lazy or omit if trimming to 3 distinct presets. |
| **Texting / iMessage** | **`$0` Dev:** **Telegram Bot API** (automated/CI) + **Linq Hobby** (`<= 20` lifetime contacts, inbound-first, no group chats) or macOS **BlueBubbles** -> **Prod:** **Linq Business** (`$260/mo`) | Abstract behind a single `ChannelAdapter` (`source: "text"`). Never waste Linq's `20` lifetime contact slots on automated tests. |
| **Virtual Cards** | **`$0` Dev:** **Stripe Issuing Test Mode** (`sk_test_...`) -> **Prod:** **Stripe Issuing Live** (`$0/mo` base, `$0.10`/virtual card) | Build ledger, spend controls, and `issuing_authorization.request` webhooks against `sk_test_...`; gate Live KYC/KYB behind `FEATURE_ISSUING_LIVE=false` until U.S. EIN + bank/Stripe underwriting clears. |

### 0.2 Recommended Phased Build Order (Minimizes Breakage on Existing Codebases)
1. **Phase 1 — Visual Shell, Theme & Chat Core:** Port `--font-*` tokens, Dark/Light tokens, `#sky-root` WebGL shader (Sec 12), 3-mode `[ Home | Chat | Projects ]` capsule, squircle CSS + `32`-stop feather masks (Sec 4), `✓ Read` receipts, and adapt existing backend stream to SSE `Patch[]` (`entry_add`, `message_update`, `tool_add`, `narration_update`) (Sec 1 & 8).
2. **Phase 2 — Onboarding Flow & Rich Cards (`Tw`):** Implement `/login` split entry, `/verify-age` gate, welcome `Home` setup cards (`connectEmail`, `weather`, keycap pills), all `17` `Tw` structured card renderers, `[data-ornamented]` tables, image lightbox, and `Open summary` modal reader.
3. **Phase 3 — Interactive Sandbox Panels & Projects:** Add `PanelKit` sandboxed iframe (`Sec 3`) + `2`-stage AST widget compiler (`Sec 10`), `Projects` threads + `•` unread badges, Search (`Top Hit`), and `website_coding_agent` multi-viewport validator + isolated `/site/:projectId` bridge (`Sec 6` & `11.1`).
4. **Phase 4 — Handoff² LiveView, Vault & Channels:** Wire Playwright/Chromium binary WebP tile-differ + `46px` Pocket LED (`Sec 2` & `9.1`), default-deny L7 detokenizing secret proxy + MCP `mcp_tool_approval` (`Sec 9.2`), Telegram/Linq `ChannelAdapter` (`Sec 11.3`), and Stripe Issuing Test Mode (`sk_test_...`) card workflows.
5. **Repo-Specific Inspection Required First:** Inspect the user's current codebase before coding to align framework (`Next.js`/`Vite`), DB ORM/Postgres migrations, existing auth provider (Better Auth / Supabase / Clerk), and configured LLM / STT / search API keys.

---

## 1. Real-Time Conversation State Machine, Patch Protocol & Wire Contracts

### 1.1 Event-Sourced Store & All 21 Patch Ops (`DpcEXolP.js` `Ce` + `$e`)

Hark's client maintains an immutable snapshot merged atomically with optimistic `pending` sends (`expectEcho(messageId)` `5_000ms` timeout) and server SSE patches (`patchSeq + 1 === seq` monotonic enforcement with `30_000ms` throttled `redial("resync")`):

```ts
export interface ConversationSnapshotData {
  log: Array<{ id: string; kind: "message" | "window" | "ask" }>;
  messages: Record<string, MessageRecord>;
  windows: Record<string, ActivityWindowRecord>;
  asks: Record<string, AskRecord>;
  requests: Record<string, RequestRecord>;         // Guarded by revision >= current.revision
  orderActions: Record<string, OrderActionRecord>; // Guarded by revision >= current.revision
  callPlans: Record<string, CallPlanRecord>;       // waiting | calling | ended | cancelled | replaced | failed
  directCalls: Record<string, DirectCallRecord>;   // above states + expired, expiresAtMs
  callQuestions: Record<string, unknown>;
  narration: { answered: boolean; since: number; visible: boolean } | null;
  pendingConnections: Record<string, unknown>;
  connectedProviders: string[];
  reconnectProviders: string[];
  proactiveTasks: Array<{ id: string; [k: string]: unknown }>;
  activeActivity: unknown[];
  onboarding?: unknown;
  patchSeq?: number;
  textTransport?: "sms" | "rcs" | "imessage";
}

export interface ActivityWindowRecord {
  id: string;
  entryKind: "window";
  role: "assistant";
  timestamp: number;
  isStreaming: boolean;
  showAgentActivityWindow: boolean;
  triggeredByMessageId?: string;
  activityWindowLines?: {
    working?: { line: string };
    done?: { line: string };
  };
  agentActivityWindow: Array<{
    dispatchId: string;
    appearedAt: number;
    startedAt: number;
    completedAt?: number;
    elapsed?: number;
    kind: string; // e.g., "browser" | "website_coding_agent" | "search" | "research"
    label: string;
    status: "working" | "completed" | "failed" | "cancelled";
    cursorLive?: boolean;
    cursor?: { x: number; y: number };
    viewport?: { width: number; height: number }; // default 1200x900
    viewUrl?: string;
    coding?: {
      phase: string; // "writing" | "done"
      projectName: string;
      filePath: string;
      iteration: number;
      maxIterations: number;
      published: boolean;
      validation?: { checksRun: number; viewports: Array<{ width: number }> };
      code?: string;
      codeLen?: number;
      codeTruncated?: boolean;
      sections?: Array<{ label: string; offset: number }>;
    };
  }>;
}

// All 21 Patch operations processed in Ce(state, patch)
export type Patch =
  | { op: "entry_add"; entry: "message" | "window" | "ask"; id: string; afterId: string | null; value: any }
  | { op: "message_update"; id: string; fields: Record<string, any> } // Note: setting isStreaming===false deletes thought & narration
  | { op: "tool_add"; id: string; value: ToolCallRecord }             // Deduplicates by dispatchId
  | { op: "tool_update"; id: string; dispatchId: string; fields: Partial<ToolCallRecord> }
  | { op: "window_update"; id: string; fields: Partial<ActivityWindowRecord> }
  | { op: "ask_update"; id: string; fields: Record<string, any> }     // Resets row when "dispatchId" in fields preserving id/at + checkpoint metadata
  | { op: "panel_add"; id: string; value: any }                       // Targets windows[id].panels if present, else messages[id].agentActivityWindow
  | { op: "panel_update"; id: string; dispatchId: string; fields: Record<string, any> } // Sets cursorLive=true whenever fields.cursor is present
  | { op: "panel_remove"; id: string; dispatchId: string }
  | { op: "request_update"; id: string; value: { revision: number; [k: string]: any } }
  | { op: "order_action_update"; id: string; value: { revision: number; [k: string]: any } }
  | { op: "call_plan_update"; id: string; value: { revision: number; [k: string]: any } }
  | { op: "direct_call_update"; id: string; value: { revision: number; [k: string]: any } }
  | { op: "call_question_update"; id: string; value: { revision: number; [k: string]: any } }
  | { op: "narration_update"; value: any }
  | { op: "pending_connection"; id: string; value: any | null }       // null removes key
  | { op: "connected_providers"; value: string[] }
  | { op: "reconnect_providers"; value: string[] }
  | { op: "proactive_task_upsert"; id: string; value: any }
  | { op: "proactive_task_remove"; id: string }
  | { op: "active_activity_set"; value: any };
```

### 1.2 SharedWorker SSE & Long-Poll Sync Protocol (`Cc_WpQ4v.js`, `worker-CCf1w_RR.js`)

* **Worker Bootstrap:** SharedWorker `"hark-connections"` (falls back to `"in_tab"`). Cross-tab logout/login sync uses `BroadcastChannel("hark-account")`.
* **SSE URLs:**
  * `GET /api/sync/conversation?conversationId={cid}&v=2&manager={id}&mode={worker|in_tab}&ids=1&beat=5`
  * `GET /api/user/events?manager={id}&mode={...}&ping=1&beat=5[&notify={installId}&nv=1]`
* **Poll Fallback URLs (observed live):**
  * `GET /api/sync/poll?conversationId={cid}&v=2&manager={id}&mode={...}&first=1` (subsequent `&cursor={cursor}&floor={floor}`) -> returns `{ cursor: string, floor: string, frames: string[] }` where each string parses to:
    * `{ type: "snapshot", shape?: "records", data: ConversationSnapshotData, hasMore: boolean, oldestCursor?: { createdAt: number; id: string } | null, repliedMessages?: MessageRecord[] }`
    * `{ type: "patches", shape?: "records", seq: number, data: Patch[], repliedMessages?: MessageRecord[] }`
* **SSE Named Events (`fmwp7HQ2.js` `db()`):** `connected`, `ping`, `message`, `serialized-error`, `return`, `error` (recognizes `X-Hark-Refusal` HTTP header).

### 1.3 `POST /api/messages/send` Request Shapes (`CnBvQBvA.js`, `BxzrqlcI.js`, `step_662.json`)

```ts
// 1. Standard chat / composer send (?cid={conversationId}, 30s timeout)
interface SendChatMessageRequest {
  timezone?: string;
  conversationId: string;
  message: string;
  idempotencyKey: string;
  responseMessageId: string;
  expectedUserId?: string;
  toolUseId?: string;
  connector?: string;
  attachments?: Array<{
    id: string; name: string; mediaType: string; size: number;
    s3Key: string; path?: string; previewUrl?: string;
  }>;
  replyTo?:
    | { kind: "message"; id: string; part?: { kind: string; label: string } }
    | { kind: "card"; id: string; item?: { kind: "email"; account: string; id: string } };
  acceptHomeCardId?: string;
  geo?: { coordinates: unknown; observedAt: string } | { label: string; region?: string };
}

// Live response (200 OK):
// { agentId, conversationId, messageId, redirected: false, success: true }

// 2. Order card inline action tap
interface SendOrderActionRequest {
  timezone?: string;
  conversationId: string;
  cardActionId: string;
  cardActionAttempt: string;
  cardActionRevision: number;
  expectedUserId?: string;
}

// 3. Site comments / hark.site interactive embed press
type SendSiteActionRequest =
  | { siteComments: { projectId: string; commentIds: string[] }; idempotencyKey: string }
  | { sitePress: { projectId: string; artifactId: string; actionId: string; itemId?: string; via?: string; clicked?: boolean } };
```

### 1.4 All 17 `Tw` Structured Assistant Card Schemas (`CnBvQBvA.js` -> `BxzrqlcI.js`)

Assistant bubbles resolve `presentation` + markdown content into one of `17` discriminated union card objects:

```ts
export type StructuredChatCard =
  | { kind: "text" }
  | { kind: "link"; url: string }
  | { kind: "links"; links: Array<{ url: string; label?: string; title?: string; image?: string }> }
  | { kind: "images"; images: Array<{ url: string; alt: string; title?: string }> }
  | { kind: "attached_images"; attachments: Attachment[] }
  | { kind: "summary"; markdown: string; title?: string; origin?: string }
  | { kind: "code"; source: string; language: string | null; title?: string }
  | { kind: "text_template"; body: string; title?: string }
  | { kind: "calendar"; event: { title: string; start: string; end?: string; url?: string }; file?: Attachment }
  | { kind: "choices"; choices: { questions: ChoiceQuestion[]; state: "open" | "answered" | "closed"; answers?: Array<{ selected: number[]; other: string | null }>; call?: { tool_call_id: string; callee: string } } }
  | { kind: "action_items"; timeWindow: { heardAfter: string; heardUntil: string } } // Polls GET /api/action-items?after=&until= every 60s
  | { kind: "table"; table: ParsedMarkdownTable; marks?: Array<Icon | null>; flights?: boolean; ornament?: string }
  | { kind: "product_grid"; table: ParsedMarkdownTable; photos: { at: number; photos: Array<{ gallery: Photo[]; at: number } | null> }; marks?: Array<Icon | null>; ornament?: string }
  | { kind: "flight_list"; table: ParsedMarkdownTable; flightColumn: number; marks?: Array<Icon | null>; ornament?: string }
  | { kind: "order_summary"; order: OrderSummaryPayload; ornament?: string; action?: { id: string; label: string; working_label?: string; done_label?: string }; cashBack?: { reward: Money; rate: number; plan: string | null }; cancelled?: true }
  | { kind: "declined"; messageIds: string[] }
  | { kind: "site_comments"; card: { projectId: string; pageTitle?: string; threads: Array<{ id: string; author?: string; where?: string; body: string; replies?: number }> } };
```

---

## 2. LiveView Binary WebP Tile & Scroll Protocol (`RrI2Uus6.js`)

Hark's "glass box" Handoff² canvas does **not** use WebRTC video. `ks(viewUrl)` subscribes to `GET /api/{liveViewBase}/events?t={token}`, decodes base64 SSE payloads into `Uint8Array`, and interprets **4 big-endian opcodes**:

| Byte 0 Opcode | Payload Binary Layout (Big-Endian `DataView`) | Client Rendering & Backpressure |
| :---: | :--- | :--- |
| **`0` Keyframe** | `[1..2] uint16 width`, `[3..4] uint16 height`, `[5..] raw WebP bytes` | Decoded via `createImageBitmap(blob, "image/webp")`, replaces full `<canvas data-live-view>` bitmap. |
| **`1` Dirty Tiles** | `[1..2] uint16 tileCount`; repeated `tileCount × (uint16 x, uint16 y, uint16 w, uint16 h, uint32 byteLen, WebP[byteLen])` | Blits only changed pixel rectangles onto canvas (zero full-frame redraw). Queue depth caps at `60` frames. |
| **`2` Scroll Delta** | `[1..2] int16 dy` (signed px), `[3..4] uint16 movedCount`, `movedCount × (uint16 x, uint16 y, uint16 w, uint16 h)`, then `uint16 dirtyCount` + dirty tiles | Copies `(x, y + dy, w, h)` from previous scratch canvas -> `(x, y, w, h)` in GPU memory, then paints edge dirty tiles! |
| **`3` Ack / Gap** | `len === 1` (`open`) or `[1..4] uint32 seq` | Tracks monotonic `lastGood`; on missing frames fires `POST .../gap?t={token}&confirmed={lastGood}&missing={seq}` (`keepalive: true`). |

* **Passive Canvas & Cursor Interpolation:** `panel_update` sets `cursorLive = true` on `fields.cursor`; coordinates normalize against `viewport` (default `1200×900`) and render a `36px` spring-scaled cursor (`ro`/`uo`). Click/keystroke events are intentionally **not** forwarded—control stays checkpoint-based (`Stop`, `Minimize`, `Expand`, or in-thread approval modals).

---

## 3. Complete `PanelKit` SDK Contract, Home Cards Schema & Sandbox Bridge

### 3.1 `PanelKit` Exports, Props & Colors (`panel-frame` + `step_617.json`)

Every Home Panel compiles a server-generated React/JSX body (`/*hark-runtime-nodes:N*/`) via **Sucrase** inside an `origin="null"` CSP `connect-src 'none'` iframe (`B7Z_HsBe.js`), backed by `react-native-web` + `react-native-svg` + `38` `PanelKit` exports:

| Export | Core Props / Behavior Verified in `panelkit_decoded.js` |
| :--- | :--- |
| **`AppPanel`** / **`Panel`** | `{ view, host, environment, savedJSON, onAction }`. Handles `phase: "loading" | "failed" | "offline" | "crashed" | "ready"` and automatic divider placement between children via `.edge` (`"text"` vs `"cells"` vs `"flat"`). |
| **`ComposableRow`** / **`ComposableCell`** | `{ slots, below?, link? }`. Up to `4` quarter-columns (`12px` gutters; width calculation `(W - 36)/4 * quarters + 12*(quarters - 1)`), supporting slot kinds `"text"` (`title`, `prominent`, `lines`, `coins`, `align: "end"`, `span: 1..4|"fill"|"hug"|"words"`), `"picture"`, `"chart"` (`points`, `openAt`, `color`), `"ring"`, and `"range"` (`from`, `to`, `scale: [min, max]`, `labels?`, `color`). |
| **`Chart`** / **`chartReading`** | `{ kind: "line" \| "bars" \| "projection" \| "pace" \| "ranked", chart\|series\|rows, rating?, section?, sectionValue?, caption?, format?, hours?: "all"\|"market", compare?: "previous-period" }`. `chartReading()` extracts probe values + delta bullets. |
| **`Ring`** | `{ rings: Array<{ progress: number; color: PanelColor }>, size: number, value?: string\|number, note?: string }` (`strokeLinecap="round"`, `-90°` start, max rings capped by `qg`). |
| **`ProgressBar`** / **`ProgressRow`** / **`SegmentedBar`** | `ProgressBar`: `{ progress: 0..1, color?, labels?, current? }`. `ProgressRow`: `{ title, line?, stages, current, picture?, link? }`. `SegmentedBar`: `{ segments: Array<{ weight?, label?, color? }> }`. |
| **`Table`** | `{ label?, numbered?: boolean, columns: string[], rows: Array<{ name, coins?, values: (string\|number)[], focus? }> }`. Right-aligned tabular values with responsive width clamping (`Q1`). |
| **`List`** / **`useList`** / **`CheckRow`** | `List`: `{ of, items, itemKey, perPage?, opensAt?: "start"\|"end", revealAdded?, add?, title?, collapse?, onDelete?, onMove? }`. Paginates overflowing rows into `"1–N of M"` bottom pager (`lt`). `CheckRow`: `{ title, done?, onToggle?, moves?: {in,out,up,down} }` with Alt+Shift+Arrow keyboard reorder & checkbox SVG. |
| **`Text`** / **`Metric`** / **`TextCell`** / **`JourneyCell`** | `Text`: `{ voice: "prose"\|"reading"\|"label"\|"empty"\|"sentence", content: string \| Array<{text, secondary?}>, trailing? }`. `Metric`: `{ value, label?, goal?, note?, change?, size?: "hero"\|"large"\|"cell" }`. `TextCell`: `{ title, when?, trailing?, lines?, action?, secondAction?, thumbnail?, coins?, progress?, dot?, link? }`. `JourneyCell`: `{ label?, from, to, link? }`. |
| **`Button`** / **`Buttons`** / **`Field`** / **`Pages`** / **`PlaybackControls`** | `Button`: `{ label, detail?, size?: "compact", run?: fn \| action, input?, ask?, compose?, link? }`. `Field`: `{ placeholder, action?, input? }`. `Pages`: `{ panes: [{title, content}], control: "arrows"\|"tabs"\|"steps", opensAt?, reached? }`. `PlaybackControls`: `{ playing, onToggle, before?, after? }`. |
| **`Coin`** / **`Icon`** (`111` **`ICON_NAMES`**) / **`Image`** | `Coin`: `{ sources: Array<{image} \| {letter, tint?}>, size?: 24 }` with circular SVG radial-shadow mask (`2px` overlap offset). `Icon`: `111` built-in `16×16` SVG glyphs (`add`, `calendar`, `cloud-sun`, `dollar`, `flame`, `heart-pulse`, `plane`, `sparkle`, `trending-up`, `umbrella`, etc.). |
| **Utilities & Hooks** | `useAction` (optimistic card updates via `DH.run`), `usePanelNow` (`"1s"`/`"100ms"`), `useTimer`, `formatNumber` (`currency`\|`percent`\|`unit`\|`time`), `clockText`, `clockSpan`, `directionsLink`, `PANEL_COLORS` (`"primary" \| "secondary" \| "track"`). |

### 3.2 Host <-> Panel `postMessage` & Validation Schemas (`D_2KujVP.js`, `B7Z_HsBe.js`)

* **Card Band Order & `13` Health States:** Bands order deterministically: `setup (0)` -> `alerts (100)` -> `connectEmail (150)` -> `panels (300)` -> `create_widget (400)`. `refreshHealth.status` values: `"ok"`, `"sign-in"`, `"reconnect"`, `"attention"`, `"retry-create"`, `"rework"`, `"limit"`, `"expired"`, `"stale"`, `"rebuilding"`, `"paused"`, `"manual"`, `"unknown"`.
* **Typed `hark.panelFrame` Bridge:**
  * *Parent -> Iframe:* `render` (`{ body, renderId, colorScheme, variables, styleSheet, contentHorizontalPadding, styleOverrides, nowMs, pendingActionIds, offline }`), `appResult` (`GET/POST /api/panel/{id}`), `styleSheet` (`GET /api/widget-styles?platform=web`, `58,705B`, cached under SHA in `localStorage["hark-widget-styles:web"]`), `brandMark` (`/api/brand-mark?domain=`), `photo` (`/api/img-proxy?url=&size=256|512|1024`), `appChanged`, `picture`.
  * *Iframe -> Parent:* `ready`, `layout` (`{ height: 0..20000, graphics: [{top, height}] }` up to `40`), `action`, `app` (`load` or `run(action, input)`), `styleSheet`, `brandMark`, `photo`, `pointer`, `menu`, `picture`, `failed`.

---

## 4. Exact Squircle Clip-Path Math, 32-Stop Feather Mask, Shaders & CSS Rules

### 4.1 Continuous-Corner Squircle Generator (`BLx-BBFN.js` & `Dy4YbuKT.css`)

Chat bubbles, cards, and Glass surfaces strip flat `border-radius` via `[data-corner-path]` and inject SVG bezier contours computed with extension ratio `1.528665`:

```ts
const EXT = 1.528665, U = [1.08849, 0.868407], L = [0.96, 0.82];
const H = [0.631494, 0.074911], C = [0.372824, 0.16906];

export function buildSquirclePath(w: number, h: number, r: number, ox = 0, oy = 0): string {
  if (w <= 0 || h <= 0 || r <= 0) return "";
  const R = Math.min(r, w / 2, h / 2), ux = Math.min(EXT * R, w / 2), ly = Math.min(EXT * R, h / 2);
  const f = (n: number) => String(Math.round(1e3 * n) / 1e3);
  const fmt = ([px, py]: [number, number]) => `${f(px + ox)} ${f(py + oy)}`;
  const seg = (span: number) => {
    const t = Math.min(Math.max((span / R - 1) / 0.528665, 0), 1);
    return [R * (L[0] + (U[0] - L[0]) * t), R * (L[1] + (U[1] - L[1]) * t)];
  };
  const corner = (orig: [number, number], dA: [number, number], dB: [number, number]) => {
    const spanA = dA[0] !== 0 ? ux : ly, spanB = dB[0] !== 0 ? ux : ly;
    const [s0, i0] = seg(spanA), [o0, u0] = seg(spanB);
    const p1: [number, number] = [H[0] * R, H[1] * R], p2: [number, number] = [C[0] * R, C[1] * R];
    const pt = ([kx, ky]: [number, number]): [number, number] => [orig[0] + dA[0] * kx + dB[0] * ky, orig[1] + dA[1] * kx + dB[1] * ky];
    return `C${fmt(pt([s0, 0]))} ${fmt(pt([i0, 0]))} ${fmt(pt(p1))} C${fmt(pt(p2))} ${fmt(pt([p2[1], p2[0]]))} ${fmt(pt([p1[1], p1[0]]))} C${fmt(pt([0, u0]))} ${fmt(pt([0, o0]))} ${fmt(pt([0, spanB]))}`;
  };
  return [
    `M${fmt([ux, 0])}`, `L${fmt([w - ux, 0])}`, corner([w, 0], [-1, 0], [0, 1]),
    `L${fmt([w, h - ly])}`, corner([w, h], [0, -1], [-1, 0]),
    `L${fmt([ux, h])}`, corner([0, h], [1, 0], [0, -1]),
    `L${fmt([0, ly])}`, corner([0, 0], [0, 1], [1, 0]), "Z"
  ].join(" ");
}

export function buildSquircleStrokeClip(w: number, h: number, r: number, stroke = 1): string {
  const outer = buildSquirclePath(w, h, r, 0, 0);
  const inner = buildSquirclePath(w - 2 * stroke, h - 2 * stroke, r - stroke, stroke, stroke);
  return inner ? `path(evenodd, "${outer} ${inner}")` : `path("${outer}")`;
}
```

### 4.2 32-Stop Feather Mask (`._19iov1e5`), Focus Ring, Shimmer & Keyframe Animations

* **Scroll Feathering (`Ddt43pZC.css`):** `._19iov1e5` applies two intersecting 32-step eased `linear-gradient` `mask-image` passes across `calc(var(--_19iov1e0, 92px) * 0..1)` top and bottom (`mask-composite: intersect`), paired with `._19iov1e6` (`height: 92px; top: 0; backdrop-filter: blur(4px)`) and `._19iov1e7` (`height: 92px; bottom: 0; backdrop-filter: blur(2px)`).
* **Focus Ring (`Ce5IqRG3.js`):** Animated SVG circular arc `path(evenodd, ...)` driven by spring constants `Fn = { response: 0.57, dampingFraction: 0.82 }` & `$n = { response: 0.375, dampingFraction: 1 }`.
* **Core Verbatim `@keyframes`:**
  * `.g89j4t1:after`: `width: 300px; filter: blur(2px); animation: g89j4t0 1.6s cubic-bezier(.65,0,.35,1) infinite;` (`translate(-100%)` -> `translate(300%)`).
  * `.me8e6oq` / `.me8e6os`: `3.888s cubic-bezier(.5,.05,.5,.95)` `360deg` rotation + `2.4s linear` `stroke-dasharray` (`0.01 99.99` -> `100 0.01`).
  * `.knin9a0..2`: `150ms` enter (`translateY(±8px) scale(.95) filter: blur(4px)` -> `blur(0)`) / `100ms` exit (`blur(8px)`).
  * `._1bu6fg0`: `position: fixed; inset: 0; pointer-events: auto; user-select: none;` blur backdrop behind right-click `Copy`/`Reply` pills.

---

## 5. WebGL Sky Controller (`/wallpaper_core.html`, `CrCWbQW-.js`) & Liquid Glass Shader

### 5.1 Host Sky Controller & Proxy Architecture (`CrCWbQW-.js` + `B0TDcfu1.js`)
* **Execution Model:** Rather than an isolated `<iframe>`, `CrCWbQW-.js` fetches `/wallpaper_core.html` (`~278KB`), extracts its single `<script>` block, mocks `window.webkit.messageHandlers.hark.postMessage`, and executes `new Function("fetch", "requestAnimationFrame", script)(rewrittenFetch, paceTimer.frames)`.
* **Same-Origin Weather/Sky Proxies:** `rewrittenFetch` transparently maps:
  * Open-Meteo Forecast -> `/api/sky/forecast?latitude=...&longitude=...&current=temperature_2m,weather_code,cloud_cover,is_day,wind_speed_10m,wind_direction_10m,relative_humidity_2m,cloud_cover_low,cloud_cover_mid,cloud_cover_high,wind_gusts_10m&hourly=visibility,direct_radiation,diffuse_radiation,shortwave_radiation,terrestrial_radiation,snow_depth,cape&forecast_hours=2&timezone=auto`
  * Open-Meteo Air Quality -> `/api/sky/air-quality` | Geocoding -> `/api/sky/geocode` | IP Locate -> `/api/sky/iplocate` | NASA GIBS VIIRS Black Marble (`2016-01-01/500m/6/{row}/{col}.png`) -> `/api/sky/skyglow/{row}/{col}`
* **Theme Overrides & Frame Pacing:** Explicit `light` theme sets `setLive(false); setTimeFlow(0); setHour(13)`, `dark` sets `hour = 23`, and `auto` restores live local solar tracking. Frame pacing throttles WebGL redraws to `16ms` (theme fade), `64ms` (active/scroll/pointer), or `60_000ms` (reduced-motion / software GPU / collapsed cadence), capturing a `48px` base64 WebP placeholder into `localStorage["hark-sky-placeholder-v2"]` on `pagehide`.
* **Verified Sky Shader Uniforms (`wallpaper_core.html`):** Vertex: `attribute vec2 aPos;`. Fragment: 4-stop vertical palette (`uC0..uC3`), domain-warped fbm clouds/precip/fog (`uDensity, uWarp, uGrain, uDrift, uPrecip, uShaft, uFog, uMilk, uDeck, uPuff, uNight, uHaze, uSquash, uTint, uTintHi, uLit`), solar/halo/crepuscular rays (`uGlowPos, uGlowCol, uGlow, uGlowSize, uRays, uRayLook, uHalo, uHaloLook, uPolar, uAureole, uWhiten, uPurple, uCrep, uDogs, uCorona`), night floor (`uFloorZ, uFloorH`), `33×33×33` color LUT strip (`uniform sampler2D uLut`, `uLutAmt`, `uTexV`), and `uAlpha` crossfade.

### 5.2 Extracted Liquid Glass Lens Fragment Shader (`main-DH2a0OMy.js`)

Verbatim extracted prefix from Hark's WebGL glass lens shader (`premultipliedAlpha: true, antialias: false, powerPreference: "low-power"`):

```glsl
// Vertex Shader
attribute vec2 aPosition;
varying vec2 vUv;
void main() {
  vUv = aPosition * 0.5 + 0.5;
  gl_Position = vec4(aPosition, 0.0, 1.0);
}

// Fragment Shader (observed portion from main-DH2a0OMy.js)
precision highp float;
varying vec2 vUv;
uniform sampler2D uSource;
uniform float uMagnification, uRefraction, uCurvature, uChroma;
uniform float uSpecular, uSheen, uSpecularWidth, uIntensity, uOverlayOnly;
uniform vec2 uCenter, uExtent;
uniform vec4 uTint;
const vec2 LIGHT_DIRECTION = vec2(-0.7071, -0.7071);

vec3 tinted(vec3 color, float alpha) {
  return min(color * uTint.rgb + uTint.rgb * uTint.a * alpha, vec3(alpha));
}
vec2 textureUv(vec2 lensPoint) { return uCenter + lensPoint * uExtent; }
float rimHighlight(float radius, vec2 direction) {
  float ring = smoothstep(1.0 - uSpecularWidth, 1.0, radius);
  ring *= ring;
  float glint = pow(max(dot(direction, LIGHT_DIRECTION), 0.0), 3.0);
  return clamp(ring * uIntensity * (uSheen + uSpecular * glint), 0.0, 1.0);
}
```
*(In the radial refraction branch `radius <= 1.0`, `edgeProgress = pow(clamp((radius - (1.0 - band)) / band, 0.0, 1.0), uCurvature)`, `sourceRadius = mix(radius, mix(radius / uMagnification, 1.0, edgeProgress), uIntensity)`, and `chroma` splits R/G/B sample radii across `uSource` before adding `rimHighlight`.)*

---

## 6. Verified Live Examples: `website_coding_agent` & `/site/:projectId` (`hark.site`)

Testing `"Build a clean minimal single-file Pomodoro timer page and publish a site preview"` live (`outputs/step_662.json`–`704.json`) confirmed the end-to-end site build flow:
1. **`website_coding_agent` Execution:** Iterates (`iteration: 2 / 3`), validates across **3 responsive viewports** (`375px`, `768px`, `1280px`; `checksRun: 29`), writes `website/index.html` (`438` lines, `8,191` chars) to `s3://sessions/{cid}/artifacts/.../website/index.html`, and generates `/api/project/{projectId}/preview.png?v=...&theme=light`.
2. **Isolated Publish Origin:** `/site/{projectId}` embeds `<iframe title="Shared page" sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-pointer-lock">` pointing at **`https://hark.site/s/{projectId}/index.html?hark_region=us&pt={signedToken}&via=app`**, wiring `hark:hello` -> `hark:allow` -> `hark:press` back into `/api/messages/send` (`{ sitePress }`).

| Streaming Activity Pill (`1440×900`) | Code Viewer Modal (`Done 1:56`, `438 lines`) | Settled Hero Preview Card (`Page built by Hark`) | Live `/site/:id` `hark.site` Embed |
| :---: | :---: | :---: | :---: |
| ![Pomodoro Streaming](../screenshots/authenticated/step_662_shot_1_pomodoro_streaming_1440.png) | ![Pomodoro Code Modal](../screenshots/authenticated/step_670_shot_1_pomodoro_activity_modal_1440.png) | ![Pomodoro Settled](../screenshots/authenticated/step_676_pomodoro_settled_1440.png) | ![Pomodoro Site](../screenshots/authenticated/step_701_shot_1_pomodoro_site_tab60_1440.png) |

---

## 7. Complete Client-Invoked Route & API Surface (`/api/*`, `/api/auth/*`, `/trpc/*`)

| Layer | Base & Transport | Verified Endpoints / Procedures |
| :--- | :--- | :--- |
| **tRPC** | `${origin}/trpc` (`httpLink` / `httpBatchStreamLink` JSONL / `httpSubscriptionLink` SSE) | `unfurl.get`, `personalization.getPreferences`, `personalization.updatePreferences`, `images.presign`, `connectors.linkSession.create`, `user.me` |
| **BetterAuth** | `/api/auth/*` (`credentials: "include"`) | `get-session`, `refresh-token`, `list-accounts`, `accounts`, `accounts/enter`, `account-switch/remember`, `sign-in/sso`, `desktop-sign-in/redeem`, `set-password`, `add-email`, `email-change/*`, `2fa/*`, `phone-number/*`, `age-check/card` |
| **Sync & Presence** | `/api/*` (`SSE` + poll + REST) | `GET /api/sync/conversation`, `GET /api/sync/poll`, `GET /api/user/events`, `GET /api/user/events/poll`, `PUT/DELETE /api/presence/sessions/{id}`, `POST/DELETE /api/devices/{installId}/live`, `GET /api/conversations/unread-count` |
| **Chat, Tools & Files** | `/api/*` (`POST`/`GET`) | `GET/POST/PATCH/DELETE /api/conversations[/main\|/status\|/locked\|/clear\|/{id}/viewed\|/unread\|/lock]`, `GET /api/search/messages?q=`, `GET /api/messages/history`, `POST /api/messages/{send,stop-tool,pause-agent,feedback,tool-response}`, `POST /api/conversations/{cid}/choices/{mid}/answers`, `GET /api/action-items`, `POST /api/files/upload/{cid}/presign`, `POST /api/files/{cid}/{aid}/finalize`, `GET /api/img-proxy`, `GET /api/brand-mark`, `WS /api/dictation/stream?v=2` (`24kHz` PCM) |
| **LiveView & Voice** | SSE + POST + LiveKit | `GET /api/{liveViewBase}/view?t=`, `GET (SSE) /api/{liveViewBase}/events?t=`, `POST /api/{liveViewBase}/gap`, `POST /api/voice/{token,session-end,setup-failure,phone/*}`, `GET /api/realtime/observability/*`, `GET/POST /api/phone/*`, `GET/POST /api/channel-bindings/*` |
| **Home & Sky** | `/api/home/*`, `/api/panel/*`, `/api/sky/*` | `GET /api/home/cards`, `GET /api/cards/page`, `PUT /api/home/cards/order`, `POST /api/home/cards/{id}/{dismiss,reply-intent,act,refresh,mail/open,mail/archive}`, `PUT .../inboxes`, `GET/POST /api/panel/{id}`, `GET /api/widget-styles?platform=web`, `GET /api/sky/{forecast,air-quality,geocode,iplocate,skyglow/{z}/{x}}` |
| **Connectors, Secrets & Org** | `/api/connectors/*`, `/api/secrets*`, `/api/scheduled-tasks*`, `/api/organization*` | `GET /api/connectors[/custom\|/organization-mcp-servers]`, `POST .../link-sessions`, `POST .../organization-mcp-servers/sign-in`, `GET/POST /api/mailboxes`, `GET/POST /api/managed-credentials`, `POST /api/kernel-profile/delete`, `GET/POST/DELETE /api/secrets*`, `POST /api/one-time-codes`, `GET /api/secret-link/{token}?envelope=1`, `GET/PATCH/DELETE/POST /api/scheduled-tasks*`, `GET/POST/PUT/DELETE /api/organization/*`, `POST/PUT/PATCH/DELETE /api/shared-skills*` |
| **Sites, Hark Card & Billing** | `/api/sites*`, `/api/hark-card/*`, `/api/billing/*` | `GET/POST/DELETE /api/sites*`, `/api/project/{id}/{preview-url,share,comments*,artifact}`, `/api/hark-card/{wallet,address,limits,rewards*,statements*,purchases*,topups*,withdrawals*,withdrawal-banks*,funding*,test-cards*,purchase-checks*}`, `POST /api/bank-links*`, `GET/POST/PUT /api/billing/{summary,auto-topup*,checkout,portal}`, `/api/account/data/*`, `POST /api/otlp/v1/{traces,metrics}` |

---

## 8. Reference Backend Design: Database, Event-Sourced Sync & SSE Fan-Out

> **Implementation Note:** Sections 8–12 are concrete reference engineering designs filling in Hark's proprietary server internals so your coding agent can implement the complete stack.

### 8.1 Core PostgreSQL Schema

```sql
CREATE TABLE users (
  id UUID PRIMARY KEY,
  email TEXT UNIQUE,
  phone TEXT UNIQUE,
  name TEXT NOT NULL,
  birth_date DATE,
  theme_preference TEXT DEFAULT 'auto', -- 'auto' | 'system' | 'light' | 'dark'
  font_preset TEXT DEFAULT 'signature', -- 'signature' | 'editorial' | 'crisp_tech' | 'apple_native'
  locale TEXT DEFAULT 'en',
  training_opt_out BOOLEAN DEFAULT TRUE,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE conversations (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL CHECK (kind IN ('main', 'project')),
  title TEXT,
  last_seq BIGINT NOT NULL DEFAULT 0,
  unread_count INT NOT NULL DEFAULT 0,
  archived_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now()
);

-- Every Patch & Snapshot mutation appends a monotonic seq per conversation
CREATE TABLE conversation_patches (
  conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq BIGINT NOT NULL,
  op TEXT NOT NULL,
  target_id TEXT,
  payload JSONB NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (conversation_id, seq)
);

-- Materialized latest state for instant snapshot hydration (/api/sync/conversation & /poll)
CREATE TABLE conversation_entries (
  conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  id TEXT NOT NULL,
  entry_kind TEXT NOT NULL CHECK (entry_kind IN ('message', 'window', 'ask')),
  position INT NOT NULL,
  role TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'web', -- 'web' | 'text' | 'send_bubble' | 'child_agent_resolved'
  body JSONB NOT NULL,
  created_at BIGINT NOT NULL,
  PRIMARY KEY (conversation_id, id)
);

CREATE TABLE home_cards (
  id TEXT PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                 -- 'widget' | 'proactivity_card' | 'connect_email' | ...
  dedup_key TEXT NOT NULL,
  band_order INT NOT NULL DEFAULT 300,
  presentation JSONB,                 -- Validated WidgetPresentationV1 or ProactivityCardPayload
  panel_data JSONB,                   -- Saved JSON for app.load() / GET /api/panel/{id}
  refresh_every_seconds INT,
  refresh_health JSONB,               -- { status, reading, freshAt, staleAfter }
  dismissed_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE (user_id, dedup_key)
);

CREATE TABLE scheduled_tasks (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  conversation_id UUID NOT NULL REFERENCES conversations(id),
  name TEXT NOT NULL,
  prompt TEXT NOT NULL,
  cron_expr TEXT NOT NULL,
  timezone TEXT NOT NULL,
  schedule_display TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active', -- 'active' | 'paused'
  text_results BOOLEAN NOT NULL DEFAULT FALSE,
  last_run_at TIMESTAMPTZ,
  next_run_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE vault_secrets (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  secret_type TEXT NOT NULL,          -- 'login' | 'api_key' | 'card_number'
  domain_pattern TEXT,
  label TEXT,
  sso_provider TEXT,                  -- 'google' | 'microsoft' | 'password'
  wrapped_dek BYTEA NOT NULL,         -- Encrypted via AWS KMS / HashiCorp Transit
  ciphertext BYTEA NOT NULL,          -- AES-256-GCM payload
  nonce BYTEA NOT NULL,
  kernel_profile_id TEXT,
  created_at TIMESTAMPTZ DEFAULT now()
);
```

### 8.2 Send & SSE Multiplex Pipeline
1. **Idempotent Send (`POST /api/messages/send`):** Check Redis key `idem:{userId}:{idempotencyKey}` (`TTL 24h`). Inside one DB transaction, lock `conversations` row, increment `last_seq` (`seq = S`), insert user `conversation_entries` + `conversation_patches` (`op: "entry_add"`), enqueue orchestrator job `{ conversationId, messageId, responseMessageId }`, and `XADD` patch to Redis Stream `stream:conv:{conversationId}`.
2. **SSE Multiplexer (`/api/sync/conversation`):** On connect, emit initial `event: connected` + full `{ type: "snapshot", patchSeq: S, data }`, then `XREAD BLOCK` on `stream:conv:{id}` emitting `{ type: "patches", seq, data: [...] }`, plus `event: ping` every `5s`.
3. **Presence & Push Arbitration (`/api/devices/{installId}/live`):** Store active device focus in Redis (`SET dev:live:{userId} {installId} EX 45`). Mobile FCM/APNs push workers check `EXISTS dev:live:{userId}` before dispatching OS push notifications—suppressing mobile alerts whenever an active web/desktop window holds focus!

---

## 9. Reference Backend Design: Handoff² Browser Runner, WebP Tile Differ & L7 Detokenizing Proxy

To replicate Hark's real-time browser streaming and zero-trust credential hygiene safely:

### 9.1 Chromium Runner + Differential Binary WebP Encoder
1. **Session & Profile Mounting:** Launch ephemeral container/microVM (or Playwright + Browserbase/Kernel API) mounting encrypted `userDataDir` snapshot keyed by `(userId, kernelProfileId)`.
2. **Screencast Tile Pipeline:** Attach CDP `Page.startScreencast({ format: 'png', quality: 90, everyNthFrame: 1 })`. Maintain a `1200×900` previous RGB buffer divided into `64×64` pixel blocks:
   * On first frame or >45% changed blocks: encode full buffer to lossy WebP (`q=80`), frame as `[0, u16(w), u16(h), ...webpBytes]`, base64-encode, and push over SSE `/api/liveview/events`.
   * On scroll (`window.scrollY` delta `dy != 0` matches previous rows shifted vertically): compute bounding `movedRects`, emit Opcode `2` `[2, i16(dy), u16(movedCount), ...rects, u16(dirtyCount), ...tiles]`!
   * Otherwise: coalesce contiguous dirty `64×64` blocks into minimal bounding rects, encode each rect to WebP, emit Opcode `1` `[1, u16(tileCount), ...tiles]`, plus periodic Opcode `3` `[3, u32(seq)]` checkpoints!

### 9.2 Default-Deny L7 Detokenizing Outbound Proxy (Never Expose Secrets to LLM)
```mermaid
sequenceDiagram
  participant Agent as LLM CUA Agent
  participant Runner as Chromium MicroVM
  participant Proxy as Default-Deny L7 Proxy (TLS MITM)
  participant Vault as KMS Vault Service

  Agent->>Runner: type(selector="#password", text="{{SECRET:amz_pw}}")
  Runner->>Proxy: HTTPS POST amazon.com/ap/signin (body contains token)
  Proxy->>Proxy: Verify dest host == secret.domain_pattern ("*.amazon.com")
  Proxy->>Vault: Unwrap DEK & decrypt AES-GCM for {{SECRET:amz_pw}}
  Vault-->>Proxy: Plaintext secret (ephemeral memory only)
  Proxy->>Proxy: Substitute token -> forward TLS upstream (scrub from logs)
  Note over Agent,Runner: If domain mismatch or checkout -> pause turn & emit secret_fill_approval!
```
* **Checkpoint Pause (`ask_update` / `displayHint`):** When CUA encounters an unknown login, CAPTCHA/2FA, `mcp_tool_approval`, or payment checkout, pause the worker coroutine on a Redis pubsub channel (`wait:ask:{dispatchId}`), emit a patch with `userInputRequest` (`secret_fill_approval` / `hark_card_purchase_check`), and resume cleanly when `/api/messages/tool-response` posts user consent or vaulted ID!

---

## 10. Reference Backend Design: Generative `PanelKit` Compiler & Refresh Scheduler

```mermaid
flowchart TB
  Prompt["User Prompt / Home Edit"] --> Stage1["LLM Stage 1: Write Async Data Fetcher (JS/Python JSON Producer)"]
  Stage1 --> Stage2["LLM Stage 2: Emit HarkRemoteWidget TSX Using 38 PanelKit Components"]
  Stage2 --> AST["AST + Security Validator: Block fetch/eval/window, Enforce <= 400 Nodes, Sucrase Dry-Run"]
  AST -->|Valid| Save["Store body + savedJSON in home_cards (band_order=300)"]
  AST -->|Error| Repair["Auto-Repair Retry or Fallback ErrorCard (fixActionId='app.fix')"]
  Save --> Ping["Emit 'home_cards' Domain Ping on /api/user/events"]
  Cron["Refresh Scheduler (refreshEverySeconds=60..3600)"] --> Stage1
```

1. **Isolated Data-Fetcher Runner:** Executes the Panel's `fetch` script in a V8 isolate / Firecracker microVM with approved connector credentials (OAuth tokens injected per-user, e.g., Open-Meteo, Yahoo Finance, Google Calendar) and writes clean normalized `savedJSON` into `home_cards.panel_data`.
2. **Self-Healing `refreshHealth` Loop:** Failed fetches transition `refresh_health.status` through `"stale"` -> `"retry-create"` -> `"broken"` while showing the last known `savedJSON` cleanly (`staleAfter` timestamp) and exposing the inline `"Fix panel"` action back into Chat.
3. **Host Style Serving:** Cache compiled React Native Web StyleSheet JSON (`styles: { dark, light }`) at `/api/widget-styles?platform=web` keyed by immutable content `sha256-...`.

---

## 11. Reference Backend Design: Orchestrator, Memory, Proactivity, Texting & Voice

### 11.1 Agent Harness & `website_coding_agent` Pipeline
* **Multi-Turn Tool Loop:** Async worker dequeues chat turns, streams incremental narration (`narration_update`) and tool pills (`tool_add` / `tool_update`) before finalizing clean bubbles (`source: "send_bubble"`).
* **Site Builder + Multi-Viewport Validator:**
  1. Generate self-contained single/multi-file HTML in workspace (`/website/index.html`).
  2. Spin up headless Chromium across `375px`, `768px`, and `1280px` viewports, checking zero console/uncaught errors, non-zero bounding boxes, contrast/overflow checks (`checksRun`), and capturing `preview.png`.
  3. On pass, upload artifact + signed preview URL to isolated origin (`sandbox-sites.yourdomain.com`, mirroring `hark.site`) with strict `Content-Security-Policy` & `postMessage` bridge (`hark:hello` -> `hark:allow` -> `hark:press`).

### 11.2 Proactive Memory Triage & Scheduled Tasks Worker
* **Email / Calendar Webhook Ingestion -> `proactivity_card`:** Gmail Pub/Sub & Microsoft Graph delta webhooks feed short-lived Redis buffers (auto-purged after `30m`), classify actionable deadlines (bills, renewals, flights, RSVPs), and upsert deduplicated `proactivity_card`s (`action`, `sentence`, `working`, `done` tenses) in `home_cards` -> emitting `"home_cards"` SSE pings.
* **Cron Scheduled Tasks Worker:** Leader-elected scheduler ticks every `30s` polling `WHERE status = 'active' AND next_run_at <= now()`. Dispatches headless orchestrator turn into the task's bound Project `conversation_id`, increments unread counter (`•` sidebar indicator), and triggers SMS (`textResults: true`) or web/mobile push if no tab holds live focus.

### 11.3 Voice Dictation (`24kHz` PCM), LiveKit Rooms & Texting Gateway
* **WebSocket Dictation (`/api/dictation/stream?v=2`):** Client `AudioWorklet` downsamples to **`24000 Hz` mono `Int16Array` PCM**. Backend forwards binary PCM chunks directly to streaming STT (e.g. Deepgram Nova / OpenAI Realtime), emitting `{ type: "transcript", text }` partials and `{ type: "final", text }`.
* **Presigned S3 Uploads:** Convert HEIC -> JPEG client-side, sign S3 `PUT` URLs (`POST /api/files/upload/{cid}/presign`), finalize metadata after upload.
* **SMS/RCS/iMessage Abstraction (`$0` Dev vs. Production):** Normalize inbound webhooks into `conversation_entries` (`source: "text"`) via a pluggable `ChannelAdapter` so consecutive texts within `18_000_000ms` (5h) group cleanly inside `IMESSAGE_CHAT_STACK`:
  * **Zero-Cost Dev/Automated Tests:** Wire **Telegram Bot API** (`$0`, unlimited via `@BotFather`, user-initiated) for CI/agent loops, plus optional **BlueBubbles** / local macOS `Messages.app` AppleScript + `~/Library/Messages/chat.db` bridge on an awake Mac for personal `$0` iMessage testing.
  * **Linq Hobby (`$0` Forever Tier) Limits:** Suitable **only for private dev/beta testing**—capped at **`20` lifetime contacts** (non-renewable slots), **inbound-first** (user must text agent first), and **no group chats**; paid Business plan with dedicated number + group chat + outbound starts at **`$260/mo`** (7-day credit-card-free Business trial available).
* **Virtual Card Issuing (`$0` Dev Sandbox vs. Live Mode Reality):**
  * **Dev Sandbox (`$0`):** Build and test against **Stripe Issuing Test Mode (`sk_test_...`)** or **Lithic Sandbox (`sandbox.lithic.com/v1`)** for free mock cards, spend controls, and real-time `issuing_authorization.request` webhooks.
  * **Live Production Catch:** There is **no free live real-money card tier**—Stripe Issuing has **`$0/mo` base subscription fee** (no monthly minimum), **but** charges per unit from card #1 (**`~$0.10`/virtual card**, `$3.50`/physical card, `1% + $0.30` cross-border + `1%` FX, `$15`/dispute) and **blocks Live Mode behind manual underwriting** (verified U.S. **EIN** + physical U.S. address for U.S. programs; consumer wallet/rewards programs like Hark Card carry strict consumer KYC + partner-bank approval on top of Stripe test approval).

---

## 12. Reference WebGL Atmospheric Sky Shader (Matched to `wallpaper_core.html` Uniforms)

Because `wallpaper_core.html`'s inline GLSL script was sanitized by headless DOM capture (`Section 5.1`), use this drop-in WebGL2/WebGL1 shader implementing Hark's exact verified uniform contract (`uC0..uC3`, `uDensity`, `uWarp`, `uDrift`, `uGlowPos`, `uGlowCol`, `uNight`, `uAlpha`) plus Open-Meteo `cloud_cover` / solar-altitude driver:

```glsl
precision highp float;
varying vec2 vUv;

uniform float uTime, uDensity, uWarp, uDrift, uNight, uGlow, uGlowSize, uAlpha;
uniform vec2  uResolution, uGlowPos;
uniform vec3  uC0, uC1, uC2, uC3, uGlowCol; // 4-stop vertical palette + sun/moon glow

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p), u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  for (int i = 0; i < 5; i++) { v += a * noise(p); p = p * 2.03 + vec2(17.1, 31.7); a *= 0.5; }
  return v;
}

void main() {
  vec2 uv = gl_FragCoord.xy / uResolution;
  // 4-stop atmospheric sky gradient
  vec3 sky = mix(uC3, uC2, smoothstep(0.0, 0.35, uv.y));
  sky = mix(sky, uC1, smoothstep(0.30, 0.70, uv.y));
  sky = mix(sky, uC0, smoothstep(0.65, 1.0, uv.y));

  // Solar / lunar aureole glow
  vec2 aspectUv = vec2((uv.x - uGlowPos.x) * (uResolution.x / uResolution.y), uv.y - uGlowPos.y);
  float glowMask = exp(-length(aspectUv) / max(0.08, uGlowSize));
  sky += uGlowCol * glowMask * uGlow * 0.45;

  // Domain-warped volumetric cloud veil driven by Open-Meteo cloud_cover
  vec2 p = vec2(uv.x * (uResolution.x / uResolution.y), uv.y * 1.4) * 2.2 + vec2(uTime * uDrift, 0.0);
  float q = fbm(p + vec2(0.0, uTime * uDrift * 0.35));
  float clouds = smoothstep(1.0 - uDensity * 0.85, 1.0, fbm(p + q * uWarp));
  vec3 cloudCol = mix(vec3(0.96, 0.97, 1.0), vec3(0.20, 0.25, 0.42), uNight);
  sky = mix(sky, cloudCol, clouds * (0.28 + 0.35 * glowMask));

  // Subtle filmic grain preventing 8-bit banding across sky gradients
  float dither = (hash(gl_FragCoord.xy + fract(uTime)) - 0.5) / 255.0;
  gl_FragColor = vec4(clamp(sky + dither, 0.0, 1.0), uAlpha);
}
```
* **Day/Sunset/Night Palette Mapping (`CrCWbQW-.js` Parity):**
  * **Day (`hour=13`):** `uC0=#4f7bb3`, `uC1=#7ea4cf`, `uC2=#acc6e3`, `uC3=#dce7f2`, `uNight=0.0` -> triggers `.theme-light`
  * **Sunset (`solarAlt ~ 0°..6°`):** `uC0=#4d5a8b`, `uC1=#7c8bb8`, `uC2=#e8a8a8`, `uC3=#f1a094`, `uGlowCol=#ffb48a`
  * **Night (`hour=23`):** `uC0=#141a35`, `uC1=#1b2447`, `uC2=#29355c`, `uC3=#374369`, `uNight=1.0` -> triggers `.theme-dark`
