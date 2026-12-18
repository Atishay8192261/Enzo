# Hark (`hark.com` / Hark Pro) — Complete UI/UX, PanelKit, Chat, Connector/MCP, Infra & Onboarding Blueprint

> **Companion Technical & Backend Spec:** For complete TypeScript wire contracts (all `21` Patch ops, `17` `Tw` card schemas, `POST /api/messages/send`, SSE/Poll frames), Binary WebP LiveView packet decoding, all `38` `PanelKit` prop signatures, continuous-corner squircle generator, `._19iov1e5` 32-stop mask, WebGL GLSL sky & Liquid Glass shaders, complete REST/tRPC/BetterAuth endpoint table, and buildable PostgreSQL/Redis/CUA-Proxy/Compiler backend designs, see **[hark_engineering_implementation_spec.md](hark_engineering_implementation_spec.md)**.

> **Verification Scope & Hygiene:** Every design token, CSS variable, blended surface material, `@keyframes` animation, PanelKit TSX primitive, BFF/tRPC/SSE payload, client runtime architecture detail, and screenshot in this blueprint was directly captured and verified from live authenticated and unauthenticated sessions on `https://hark.com` (Desktop `1440×900`, Tablet `768×1024`, Mobile `390×844` across both **Night/Auto** and live-switched **Light** themes), production bundle analysis on `https://assets.hark.com/assets/`, official Apple App Store (`id6772362941`, v3.5.0) and Google Play (`com.hark.android`) listings, and public Hark docs/community tooling (`Javis603/token-monitor`, `3056810551/magpie-hark-web`, `MidnightLabDev/desk-for-hark` desktop wrapper, RFC 9421 `HarkBot/1.0`, Rewards Terms PDF `2026-11-13`). Unrelated entities (`harkstudio.io`, `handoff.computer`, `harktime.com`, `harksys.com`) are excluded. Inferred backend internals not publicly exposed in client code are labeled **[Inferred]**.

---

## 1. Visual Identity & Design Philosophy ("The Apple of AI Agents")

Hark's aesthetic—led by former Apple industrial designer **Abidur Chowdhury**—reimagines a personal AI agent as a **calm, single-thread atmospheric OS** rather than a SaaS chatbot with a thread list:

1. **Zero Chat-History Sidebar:** There is **no** left-hand list of dozens of old chats. Three spatial modes switch via a centered pill capsule: **`Home`** · **`Chat`** · **`Projects`**. Texting over iMessage/RCS/SMS flows right into the same persistent thread.
2. **A Living WebGL Atmospheric Canvas Behind Everything:** Every screen floats over `#sky-root` (`100dvh` `<canvas id="gl">` via `/wallpaper_core.html` synced to coordinates, Open-Meteo meteorological data, and `--sky-placeholder` WebP fallback), continuously morphing across Dawn, Day, Sunset (`#7c8bb8` -> `#e8a8a8` -> `#f1a094`), and Night (`#1b2447` -> `#29355c`), or delegating directly to Metal/native sky on macOS (`[data-native-sky]`).
3. **Editorial Serif + Geometric Sans + Monospace:** Headlines, `"hark can do more"`, `Summary` card titles, and tab educational copy use **`Hark Serif`** (`300`/`400`/`500`/`700` normal & italic) + **`ivar-display`**, while all UI chrome, chat bubbles, tabular financials, and PanelKit widgets use **`GT Standard L`** (app), **`GT Standard M`** (marketing), and **`GT Standard Mono`**.
4. **Calibrated Glass Materials, Squircle Clip Paths & Tactile Metaphors:** Bubbles use exact continuous-corner squircle SVG `clip-path`s (`div[data-corner-path]`, `span[data-continuous-fill]`), PanelKit algebraic compositing (`plus-lighter`, `color-dodge`, `soft-light`), monochrome sparklines (*"panels don't do color"*), keycap verb buttons (`[Request]`, `[Show]`), and a bottom **`✓ Read`** receipt + **`•`** sidebar unread dot.
5. **Glass-Box Handoff² + Hardware "Pocket" LED Lens:** When **Handoff** runs, a `4:3` (`370×277` / `max-width: 512px`) preview streams **binary WebP keyframes, dirty tiles, and scroll deltas** (`SSE .../events?t=...`) onto `<canvas data-live-view>`, docking when minimized into a circular `46×46px` **Pocket lens** (`._1hjtqo97`) beside `Message Hark` that lights up with a glowing burnt-orange rim (`--system-orange: #FF4D00`) whenever action is required.

---

## 2. Complete Design System: Typography, Colors, Materials, Squircle CSS & Light Mode

### 2.1 Typography, Font Stack & Responsive Scales (`BuCPH4kV.css`, `panel-frame`)

Observed across the Vite SPA (`Ddt43pZC.css`, `BuCPH4kV.css`), `PanelKit`, and marketing Next.js bundles (`assets.hark.com/fonts/`):

| Role | Exact Font Family | Weights / Faces Observed | Line Height & Fallback |
| :--- | :--- | :--- | :--- |
| **App UI & Chat** | `"GT Standard L"` | `300`, `400` (`LRegular`), `500` (`LMedium`), `600` (`LSemibold`), `700` + `NotoSans-CurrencySigns.woff2` | `"GT Standard L Fallback"` (`ascent: 97%`, `descent: 19%`, `size-adjust: 98.2%–100.1%`), `-apple-system, BlinkMacSystemFont, sans-serif`; `1.3x` in Panels, `19px` in Chat (`15px` base) |
| **Brand Editorial** | `"Hark Serif"` / `hark-serif` + `ivar-display` | `HarkSerif1-LightItalic` (`300 italic`), `HarkSerif1-Medium` (`500`), `hark-serif` (`300/400/500/700`), `ivar-display-regular.woff2` | `Georgia, serif`; `line-height: 1.12` display / `1.3` in Panels |
| **Marketing Body & CTA** | `gt-standard-m-standard` / `s-standard` | `400`, `500`, `700` (normal & oblique `.woff2`) | System sans |
| **Monospace** | `"GT Standard Mono"` | `GTStandardMono-Regular` (`400`), `GTStandardMono-Medium` (`500`) | `ui-monospace, monospace` |

* **PanelKit Type Scale (`ao`):** `h0` (`48px` Medium), `h1` (`32px` Regular), `h2` (`24px` Medium), `h3` (`20px` Medium), `body1`/`body1Medium`/`body1Bold` (`15px`), `body2*` (`14px`), `captions1*` (`12px`), `mono1` (`12px` Mono), `harkSerifH2*` (`24px`), `harkSerifBody1*` (`16px`) — all with `lineHeight = Math.round(size * 1.3 * 1000) / 1000`.
* **App CSS Spacing, Radius & Shadow Scale (`BuCPH4kV.css` `.mr6c8q0`):**
  * Spacing (`--mr6c8q1..f`): `2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 44, 48, 64px`
  * Radii (`--mr6c8q1s..20`): `4, 8, 12, 16, 20, 24, 32, 40px, 9999px` (capsules)
  * Blur tiers (`--mr6c8q2a..2f`): `4, 8, 16, 20, 24, 50px` (`100` in PanelKit canvas)
  * Z-index scale (`--mr6c8q2r..33`): `0, 1, 10, 20, 30, 40, 50, 1000, 2000, 3000, 4000, 5000, 9000`
  * Elevation shadows (`--mr6c8q26..29`): `0 2px 8px rgba(0,0,0,.2)`, `0 4px 16px rgba(0,0,0,.15)`, `0px 4px 8px rgba(0,0,0,.25)`, `0 8px 24px rgba(0,0,0,.4)`, `0 8px 40px #1d1d1f1f`, hover `0px 14px 56px rgba(29,29,31,.2)`, lift `0px 16px 80px rgba(29,29,31,.16)`.
* **Final Typography & Dual-Theme Decision (Locked for Coding Agent):**
  * **Keep BOTH Themes (`.theme-dark` Night + `.theme-light` Day/Sunset + `Auto`):** Driven from one CSS variable system (`Ddt43pZC.css`) + WebGL `uNight` shader switch.
  * **Default Font Stack (`Preset 1: Signature`):** Preload **`Newsreader` (`500` + `300 italic`) + `Inter` (`tabular-nums`) + `JetBrains Mono`** globally as the default Hark aesthetic (~60–80 KB WOFF2).
  * **How to Keep All 4 Font Presets Without Bloat or Overlap (See [hark_font_pairing_playground.html](hark_font_pairing_playground.html)):** Define `--font-editorial`, `--font-ui`, and `--font-mono` tokens and lazy-load non-default `.woff2` files **only** when switched in `/settings/system-preferences` (`users.font_preset`):
    1. **`signature` (Default — Closest to Hark):** `Newsreader` (`500` + `300 italic`) + `Inter` (`tabular-nums`) + `JetBrains Mono`
    2. **`editorial` (Zero-Overlap Contrast):** `Instrument Serif` (`400` + `italic`) + `Plus Jakarta Sans` + `JetBrains Mono`
    3. **`crisp_tech` (Optional Swiss Variant):** `Source Serif 4` (`500` + `300 italic`) + `Geist` + `JetBrains Mono` *(note: `Inter` and `Geist` look nearly identical in `13–15px` UI chrome; include all 4 if a switcher is built, or keep only `signature` + `editorial` + `apple_native` for zero redundancy)*
    4. **`apple_native` (`0 KB` OS Mode):** `ui-serif` (`"New York"`, `Charter`) + `-apple-system` (`SF Pro Text`) + `ui-monospace` (`SF Mono`)
  * Apply `@font-face` metric overrides (`ascent-override`/`size-adjust`) on fallback faces to prevent CLS when lazy-loading presets.

---

### 2.2 Complete Light Mode vs. Dark Mode CSS Custom Properties (`Ddt43pZC.css`)

Switching `/settings/system-preferences/theme` live (`Auto` | `System` | `Dark` | `Light`) toggles `<html class="theme-light" data-theme="light" style="color-scheme: light">` vs `.theme-dark` / `:root` (`color-scheme: dark`) and swaps the `--sky-placeholder` WebP canvas:

```css
/* Extracted verbatim from https://assets.hark.com/assets/Ddt43pZC.css */
:root, .theme-dark {
  color-scheme: dark;
  --text: #ffffff;
  --bg: #000000;
  --surface-secondary: #1c1c1e;
  --overlay-surface: rgba(0, 0, 0, 0.9);
  --modal-scrim: rgba(0, 0, 0, 0.32);

  /* Ink & Fills */
  --text-primary: rgb(245, 245, 247);          /* #F5F5F7 */
  --text-secondary: rgba(245, 245, 247, 0.5);
  --text-tertiary: rgba(245, 245, 247, 0.3);
  --text-primary-on: rgb(29, 29, 31);          /* #1D1D1F ink on white pills */
  --fill-primary: rgb(245, 245, 247);
  --fill-primary-on: rgb(29, 29, 31);
  --fill-tertiary: rgba(245, 245, 247, 0.05);

  /* Hairline Strokes */
  --stroke-primary: rgba(245, 245, 247, 0.14);
  --stroke-secondary: rgba(245, 245, 247, 0.07);
  --stroke-primary-on: rgba(29, 29, 31, 0.1);
  --stroke-composer: rgba(29, 29, 31, 0.5);

  /* Frosted Glass Surfaces */
  --bubble-user-bg: rgba(29, 29, 31, 0.3);
  --bubble-agent-bg: rgba(29, 29, 31, 0.7);
  --composer-bg: rgba(29, 29, 31, 0.618);
  --thin-bg: rgba(29, 29, 31, 0.615);
  --regular-bg: rgba(29, 29, 31, 0.618);
  --regular-solid-bg: rgba(29, 29, 31, 0.96);
  --regular-opaque-bg: rgba(29, 29, 31, 1);
  --cell-bg: rgba(255, 255, 255, 0.05);
  --connector-cell-bg: rgba(29, 29, 31, 0.2);
  --accent-glass-bg: rgba(58, 58, 62, 0.6);
  --handoff-inner-glow: inset 0px 0px 10px 2px rgba(29, 29, 31, 0.07);

  /* Semantic Status */
  --color-info: #A1D0FF;
  --color-success: #96F0B0;
  --color-error: rgba(255, 100, 100, 0.9);
  --color-warning: rgba(255, 200, 50, 0.8);
  --color-attention: #FF4D00;
  --color-loved: #F68EE6;
  --system-green: rgb(0, 166, 101);
  --system-red: rgb(241, 85, 91);
  --system-orange: rgb(255, 77, 0);
}

.theme-light {
  color-scheme: light;
  --text: #000000;
  --bg: #ffffff;
  --surface-secondary: #f3f5fa;
  --overlay-surface: rgba(255, 255, 255, 0.9);
  --modal-scrim: rgba(29, 29, 31, 0.18);

  --text-primary: rgb(29, 29, 31);
  --text-secondary: rgba(29, 29, 31, 0.5);
  --text-tertiary: rgba(29, 29, 31, 0.3);
  --text-primary-on: rgb(249, 249, 250);
  --fill-primary: rgb(29, 29, 31);
  --fill-primary-on: rgb(249, 249, 250);
  --fill-tertiary: rgba(29, 29, 31, 0.05);

  --stroke-primary: rgba(29, 29, 31, 0.14);
  --stroke-secondary: rgba(29, 29, 31, 0.07);
  --stroke-primary-on: rgba(255, 255, 255, 0.1);
  --stroke-composer: rgba(245, 245, 247, 0.5);

  /* Inverted Light Sky Frosted Glass */
  --bubble-user-bg: rgba(255, 255, 255, 0.3);     /* Translucent mist */
  --bubble-agent-bg: rgba(255, 255, 255, 0.98);   /* Solid luminous card */
  --composer-bg: rgba(255, 255, 255, 0.55);
  --thin-bg: rgba(255, 255, 255, 0.55);
  --regular-bg: rgba(255, 255, 255, 0.668);
  --regular-solid-bg: rgba(255, 255, 255, 0.96);
  --regular-opaque-bg: rgba(255, 255, 255, 1);
  --cell-bg: rgba(255, 255, 255, 0.6);
  --connector-cell-bg: rgba(255, 255, 255, 0.8);
  --accent-glass-bg: rgba(255, 255, 255, 0.45);
  --handoff-inner-glow: inset 0px 0px 10px 2px rgba(255, 255, 255, 0.07);

  --color-info: #005AD7;
  --color-success: #0F9D58;
  --color-error: #D64545;
  --color-warning: #B45309;
  --system-red: rgb(218, 47, 53);
}
```

#### PanelKit Blended Material Algebra, Feathering Masks & Animations
* **Blended Surface Material Recipes (`PanelKit` `z`):** Light mode surfaces combine optical blend layers rather than flat opacity alone:
  * `harkRegularLight`: `[#FFFFFF @ 0.05 (plus-lighter), #FFFFFF @ 0.65 (color-dodge)]` | `harkRegularDark`: `[#1D1D1F @ 0.55 (normal), #1D1D1F @ 0.15 (soft-light)]`
  * `chatBubbleAgentLight`: `[#FFFFFF @ 0.9 (soft-light), #FFFFFF @ 0.8 (normal)]` | `chatBubbleUserLight`: `[#FFFFFF @ 0.5 (soft-light)]`
  * `composerMaterialLight`: `[#FFFFFF @ 0.1 (plus-lighter), #FFFFFF @ 0.5 (color-dodge)]` | `systemOrangeTint`: `[#FF4D00 @ 0.05 (normal), #FF4D00 @ 0.1 (soft-light)]`
* **CSS `@property` Transitions (`Dy4YbuKT.css`, `EgAV4V-P.css`):** Registers `--continuous-fill`, `--continuous-fill-image`, `--continuous-backdrop`, `--continuous-stroke`, `--continuous-stroke-width`, `--continuous-inset` (`syntax: "*"`, `inherits: false`) with `--mode-ease: cubic-bezier(.45, 0, .55, 1)` and `--mode-dur: .8s`. Interactive elements layer `<div class="wash hoverWash">` + `<div class="wash pressWash">` + `.press-scale` (`scale: .97; transition: scale .12s ease-out`).
* **32-Stop Edge Feathering Masks (no `.edgeBlur` class exists):** Instead of a hard header/composer edge, Hark uses **`._19iov1e5`** (`Ddt43pZC.css`: 32-stop eased `linear-gradient` `mask-image` driven by `--_19iov1e0: 92px`), **`.me8e6ov`** (`BB8v4PSk.css`: `backdrop-filter: blur(10px)` + gradient mask), **`.vqouum0..2`** (`C-sx2Nsy.css`), and **`._151xtfxz`** (`linear-gradient(to bottom, black calc(100% - 40px), transparent)`).
* **Exact Keyframes & Physics:**
  * **Orbital SVG Spinner (`BB8v4PSk.css`):** `.me8e6oq` rotates 360° (`me8e6op`, `3.888s cubic-bezier(.5,.05,.5,.95) infinite`) while `.me8e6os` sweeps `stroke-dasharray` (`me8e6oo`, `2.4s linear infinite`).
  * **Shimmer Sweep (`z8K199uP.css`, `BMnb0Qwc.css`):** `.g89j4t1:after` sweeps `300px` `blur(2px)` over `1.6s cubic-bezier(.65,0,.35,1)` (`@keyframes g89j4t0`); cursor blink `r0ma340`.
  * **Composer Height Morph (`C-sx2Nsy.css` `._7ol3wd5`):** `height calc(var(--hark-time-scale, 1) * .715s) cubic-bezier(.3, .7, .35, 1) calc(var(--hark-time-scale, 1) * .13s)`.
  * **PanelKit Spring Physics (`Hp`, `un`, `Ca`):** Enter `{response: 0.39, dampingFraction: 0.93}`, Exit `{response: 0.35, dampingFraction: 0.95}`, Digit Roller `{response: 0.5, dampingFraction: 1, staggerSeconds: 0.02, blurPx: 1.5}`, AAW fold `Ca` (`slide: 300`, `width: 200`, `mark: 260`, `blurIn: 3`, `blurOut: 5`).

### 2.3 Visual Comparison: Night / Dark vs. Live Light Mode vs. Sunset / Daytime

| Night Split-Screen Auth (`/login`) | Live Light Mode Chat + Home (`1440×900`) | Live Light Mode Settings (`/settings`) | Live Light Mode Connections |
| :---: | :---: | :---: | :---: |
| ![Login Night](../screenshots/public/step_74_shot_1_desktop_login_1440.png) | ![Light Mode Split](../screenshots/authenticated/step_497_shot_3_phase1_light_chat_home_1440.png) | Light Settings _(left out of this copy: it showed the account's email address or sign-in sessions)_ | ![Light Connections](../screenshots/authenticated/step_497_shot_2_phase1_light_connections_1440.png) |

| Light Mode Full-Screen Home (`1440×900`) | Light Mode Mobile Home (`390×844`) | Sunset Action Buttons Showcase | Daytime Sky 4-Panel Showcase |
| :---: | :---: | :---: | :---: |
| ![Light Full Home](../screenshots/authenticated/step_537_shot_1_phase1_light_morning_briefing_scrolled_1440.png) | ![Light Mobile Home](../screenshots/authenticated/step_497_shot_4_phase1_light_chat_390.png) | ![Sunset Action Buttons](../screenshots/public/step_27_shot_6_d1440_action_buttons.png) | ![Daytime Panels](../screenshots/public/step_27_shot_7_d1440_panels.png) |

Notice how Light Mode flips **`.bubble-agent`** to `rgba(255,255,255,0.98)` + dark ink while **`Action Required`** and consumer sign-in pills invert to solid `#1d1d1f` with white text, whereas in Night Mode those action pills invert to crisp white (`#f5f5f7`) with dark ink.

---

## 3. UI/UX Micro-Details: Idle Chat, Cards, PanelKit Runtime & Live Preview

### 3.1 Idle Chat, Ambient Clock, Search, Dictation & Bubble Micro-Interactions
* **Collapsed Home + Vertical Ambient Clock:** Top bar shows `Search` (`🔍`) top-left, `[ Home | Chat | Projects ]` centered capsule (`height: 44px`, `padding: 0 20px`), and Avatar top-right. When Home is collapsed, the far-left margin displays a vertical lock-screen clock (`Mon / 14 Dec / 21:51`).
* **Idle Welcome Composer:** Opens with 3 warm personalized bubbles (*"Hey atishay, I'm Hark..."*), an inline white `"Sign in to Google"` pill, and a rotating prompt placeholder (`"Get a bánh mì off DoorDash"`, etc.) with a `↺` cycle button (`S7` in `main-DH2a0OMy.js`). Once active, `+` (`Upload file`, `Take photo`) and `🎤` (`Start dictation` -> turns burnt orange `#FF4D00` circle when active) sit inside the right edge of the composer pill.
* **iMessage Micro-UX (`step_487_shot_1`, `step_553_shot_4..7`, `step_572_shot_1`):**
  * **`✓ Read` Receipt:** Under the latest right-aligned user bubble sits a subtle `... Read` indicator (`_2dh2kq4`).
  * **Hover Timestamps:** Hovering any bubble reveals its crisp timestamp (`21:51`, `22:08`) beside the bubble (`pointer-events: none`) with no cluttered floating toolbar.
  * **Right-Click / Hold Blur Overlay (`div._1bu6fg0`):** Right-clicking (or long-pressing) a bubble or Home Panel blurs/dims the background thread and reveals two stacked pill buttons (`164×38px`): **`Copy`** and **`Reply`** (`Ef` swipe-to-reply on touch). Clicking anywhere on the backdrop dismisses it.
  * **Populated Search (`GET /api/search/messages?q=weather`):** Preserves actual left/right message alignment inside each Search row, split into **`Top Hit`** (featured snippet card + `Today >`) and **`Messages`** (bolded query match terms + bottom scroll fade).
  * **Unread Sidebar Dot (`•`) & Scroll Pill (`⌄`):** Background Project completions light up a crisp white `•` dot beside the project title (`step_587_shot_2`), while scrolling up surfaces a floating circular `⌄` jump-to-bottom button above the composer (`step_572_shot_1`).

| Collapsed Home + Ambient Clock | Expanded Home + Chat | Populated Search (`Top Hit`) | Hover Time + `Copy`/`Reply` Blur Menu | Orange Active `🎤` Dictation |
| :---: | :---: | :---: | :---: | :---: |
| ![Collapsed Home](../screenshots/authenticated/step_191_shot_4_home_desktop_1440.png) | ![Expanded Home](../screenshots/authenticated/step_201_shot_2_home_expanded_desktop_1440.png) | ![Search Populated](../screenshots/authenticated/step_553_shot_4_phase2_search_populated_weather_1440.png) | ![Right Click Copy Reply](../screenshots/authenticated/step_572_shot_1_phase2_morning_panel_rightclick_1440.png) | ![Dictation Orange](../screenshots/authenticated/step_553_shot_7_phase2_dictation_clicked_1440.png) |

---

### 3.2 Rich Information Presentation: Weather, News, Tables, Reports & Image Lightbox
Tested live inside isolated Projects (`/project/<uuid>`), capturing every streaming state and card layout:
1. **Home Weather Card & In-Chat 5-Day Ornate Forecast (`_2x9hjr2`):**
   * **Home Special Card (`kind: "weather"`):** Opens with dual-tone inline prose (bright key phrases vs 50% muted filler words), 3 equal inset tiles (`rgba(255,255,255,0.05)`, `12px` radius): `Scattered Clouds 51°F` | `Feels like 49°` | `Sunset 4:50 PM`, plus `"Based on approximate location."` and `"Share your location"`.
   * **In-Chat Weather & Tables (`step_583_shot_1`):** Streams `"Using my computer"`, renders an inline `New York 5-Day Forecast` dark-glass table (`Day`, `Conditions`, `High`, `Low`, `Rain chance`), and attaches a crisp **`[data-ornamented]` comment bubble physically overlapping the bottom-left corner of the table (`margin-top: -16px; margin-left: 16px;`)**!
2. **News Briefings & Deep Research Summary Reports (`step_580_shot_1`, `step_583_shot_2`):**
   * Long research/news outputs collapse cleanly into a clickable **`Open summary`** card (`Hark Serif` headline + first bullets + bottom gradient fade mask). Clicking expands the full-screen **`Summary`** reader modal with clickable underlined source links (`CNBC / Reuters`, `TrendForce`), bullet takeaways, 6-column Markdown comparison tables, top-left `Collapse`, and top-right `•••` **`Summary actions`** (`↩ Reply`, `❐ Copy`, `⬇ Download`).
   * **Wide Research (`run_wide_research` `Sd`/`Nd`/`bd`):** Streams a live 10-row table preview with ok/total/failed counters and a downloadable `wide-research/output.csv`.
3. **Structured Message Archetypes (`Tw` in `BxzrqlcI.js`):** Beyond prose & tables, Assistant messages render `link`/`links`, `images` (`imageStack` + full-screen Lightbox with `Close`, filename header, and white `Download` pill), `code` (Shiki dark/light blocks), `text_template` (inline editable email/SMS draft + `Send`), `calendar` (`.ics` card), `choices`, `action_items`, `product_grid`, `flight_list` (with `nonstop` badge), `order_summary` (itemized tax/fees ledger + masked card `VISA •••• 8362` + black checkout pill), `declined`, and `site_comments`.
4. **Proactive / Scheduled Task Flow (`step_587_shot_1`, `step_596_shot_3`):** Asking `"Remind me every Friday at 5pm..."` streams `"Read"` -> `"Updating memory"` and creates a persistent cron task visible in `/settings/scheduled-tasks`.
5. **Image Generation + Halftone Canvas -> Lightbox (`step_587_shot_2`, `step_596_shot_1..2`):** Streams `"Creating an image"`, animates a procedural `<canvas>` halftone wave during generation, displays a `288×160` rounded thumbnail (`group "1 photo"`), and opens a blurred lightbox modal.

| News `Open summary` Card | Expanded `Summary` Modal + Table | In-Chat Weather + Overlapping Ornament | Image Gen Card (`288×160`) | Image Lightbox + `Download` Pill |
| :---: | :---: | :---: | :---: | :---: |
| ![News Card](../screenshots/authenticated/step_580_shot_1_phase2_project_news_settled_1440.png) | ![News Summary Modal](../screenshots/authenticated/step_583_shot_2_phase2_project_news_summary_modal_1440.png) | ![In-Chat Weather Table](../screenshots/authenticated/step_583_shot_1_phase2_project_weather_settled_1440.png) | ![Image Gen Card](../screenshots/authenticated/step_596_shot_1_phase2_imggen_settled_1440.png) | ![Image Lightbox](../screenshots/authenticated/step_596_shot_2_phase2_imggen_lightbox_1440.png) |

---

### 3.3 PanelKit Runtime (`panel-frame-6c4144a7ef4a.js` & Live `Market & Tech Pulse` Chart Panel)

Hark Panels are **not** rigid JSON block configs — live inspection of `panel-frame-6c4144a7ef4a.js` and `Market & Tech Pulse` (`GET /api/home/cards?widgetRuntimeVersion=3.1.0`) proves Hark compiles **TypeScript/JSX source strings (`HarkRemoteWidget.tsx`) client-side via Sucrase** (`production: true`) inside an **`origin="null"` CSP `connect-src 'none'` iframe**, alongside an inert instant-paint static HTML cache (`ff`, `sandbox=""` `inert aria-hidden="true"`):

* **Zero-Network Widget CSP (`B7Z_HsBe.js` `pf`):**
  ```html
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src https://assets.hark.com 'unsafe-eval'; style-src 'unsafe-inline'; img-src https://hark.com https: data:; font-src https://assets.hark.com data:; connect-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'">
  ```
* **Execution Scope Injected Into Every Panel (`__harkPanelKit_app_kit_*`):**
  * `React` + `ReactNative` (`react-native-web` + 5 styled overrides: `WidgetView`, `WidgetText`, `WidgetImage`, `WidgetPressable`, `WidgetScrollView`) + **`ReactNativeSvg`** (`Svg`, `Path`, `Rect`, `Circle`, `Line`, `LinearGradient`, `RadialGradient`, `FeGaussianBlur`, `FeDropShadow`, etc.) + time-pinned `Date` Proxy (`nowMs`).
  * **Complete `PanelKit` Component Library:** `AppPanel`, `Panel`, `List`, `ComposableRow`, `ComposableCell`, `Chart`, `Ring`, `ProgressBar`, `ProgressRow`, `SegmentedBar`, `SideBySide`, `Table`, `Text`, `TextCell`, `JourneyCell`, `CheckRow`, `Coin`, `Metric`, `Field`, `Button`, `Buttons`, `Pages`, `PlaybackControls`, plus helpers (`chartReading`, `clockSpan`, `clockText`, `directionsLink`, `formatNumber`, `useAction`, `useList`, `usePanelNow`, `useTimer`).
  * **`GET /api/widget-styles?platform=web` (`58,705` bytes, `v: 1`):** Supplies `240+` matching `dark` & `light` style classes (`chart*`, `chartHorizontal*`, `chartVector*`, `dayHero`/`dayGrid`/`dayJoinSoon`, `heatmap*`, `inboxMenu*`, `progress*`, `rangeTempCold..Scorching`, `ringQuarter1..4`, `sparkline`, `streak*`, `tabDotRing*`), cached via SHA-256 in `localStorage["hark-widget-styles:web"]`.
* **Live Chart & Tracker Design (`Market & Tech Pulse`, `step_612_shot_1` & `2`):**
  * *"The badges use up and down arrows instead of green and red, since panels don't do color."* (`▾ 3.07%` monochrome pills).
  * Dual-tone summary header (`0 of 3` white + `up today;` muted + `NVDA` white + `moved most,` muted + `▾ 3.07%.` white), brand Coin icons (`apple.com`, `nvidia.com`, `microsoft.com`), SVG area sparklines against dotted `previousClose` lines, tabular prices (`$332.67`, `$123.62`, `$428.19`), and `"Today’s Move"` zero-centered diverging horizontal range bars (`kind: "range"`, `scale: [-t, t]`).
  * Data refreshes via `GET /api/panel/<id>` (`refreshEverySeconds: 60` when active), or reactively when `/api/user/events` SSE emits `"home_cards"` domain pings; exposes `13` `refreshHealth` states and inline `Fix panel` prompt actions.
* **Home Band Ordering (`D_2KujVP.js` `Ho`) & Card Kinds:** Bands order deterministically: `setup` (`0`) -> `alerts` (`100`, `proactivity_card` with `idle`/`working`/`done` tenses + `30s` reset + long-press lift menu) -> `connectEmail` (`150`) -> `panels` (`300`, `widget` / `panel`) -> `create_widget` (`400`, with 5 `examplePrompts` for Workouts, Commute, Stocks, Local News, Packages). Also supports `brief`, `pulse`, `pattern_suggestion`, `task_result`, `rule`, `mobile_apps`, `suggest_connection`, and `mac_access`.

| Expanded `Market & Tech Pulse` + `Morning Briefing` (`1440×900`) | Mobile `Market & Tech Pulse` + Orange Pocket (`390×844`) | Full-Screen Home `Market & Tech Pulse` (`1440×900`) | `+ Create a new panel` Overlay |
| :---: | :---: | :---: | :---: |
| ![Market Pulse Split](../screenshots/authenticated/step_612_shot_1_phase2_home_market_pulse_expanded_1440.png) | ![Market Pulse Mobile](../screenshots/authenticated/step_612_shot_2_phase2_home_market_pulse_mobile_390.png) | ![Market Pulse Fullscreen](../screenshots/authenticated/step_612_phase2_home_fullscreen_market_pulse_1440.png) | ![Create Panel](../screenshots/authenticated/step_216_shot_2_create_panel_clicked_desktop_1440.png) |

---

### 3.4 Live Browser Preview ("Glass Box" Handoff² & Pocket Lens `RrI2Uus6.js`)

Inspected directly in `RrI2Uus6.js` + `BMnb0Qwc.css` + `BB8v4PSk.css` + live `weather.gov` / Amazon / DoorDash / Netflix / Notion sessions:
1. **Binary WebP Tile + Scroll-Motion SSE (NOT WebRTC Video):** `ks(viewUrl)` converts `.../view?t=...` -> `GET /api/liveview/events?t=<token>` and receives 4 packet opcodes:
   * `0`: full keyframe `(w, h, WebP)`
   * `1`: dirty WebP tile rects `[(x, y, payload)]`
   * `2`: scroll compensation delta `(dy, movedRects, dirtyTiles)`
   * `3`: ack sequence `seq` -> client posts `POST .../gap?t=...&confirmed=...&missing=...`
   Decoded via `createImageBitmap(..., "image/webp")` onto `<canvas data-live-view="true">`.
2. **Smooth Cursor Overlay (`uo`/`ro`) & Passive Checkpoint UX:** When `cursorLive` is active, interpolated cursor coordinates overlay cleanly over the `1200×900` fallback viewport. However, `<canvas data-live-view>` is **strictly passive** (no direct click/keystroke forwarding)—interactive user control uses **`Stop`** (`/api/messages/stop-tool` or `/pause-agent`), **`Minimize`**, **`Expand`** (HTML `:popover-open` morph to `min(90%, 1080px, calc(70vh * 4 / 3))`), or in-chat checkpoint cards (`Er` secret fill, `Cr` purchase check, `Mr` payment challenge, `Dr` WebAuthn, `Tt` `secure_screen`).
3. **Minimized `46×46px` Pocket Lens (`._1hjtqo97`):** Morphs next to `Message Hark` (`_1hjtqo92[data-docked]`), showing miniature `<canvas data-live-view>` + magnifying `<canvas data-pocket-lens>` (`92×92`), lighting up with a bright **`--system-orange` (#FF4D00) LED glow** (`color-mix(in srgb, var(--system-orange) 30%, transparent)` `plus-lighter` + `80%` inset ring) whenever `data-needs-input="true"` (`step_612_shot_2`, `step_378_shot_1`)!

| Handoff Loading Cone | Live Streaming Frame | Glowing Orange Pocket Lens (`46px`) | Expanded `:popover-open` Activity Modal |
| :---: | :---: | :---: | :---: |
| ![Handoff Loading](../screenshots/authenticated/step_262_shot_3_chat_handoff_live_preview_1440.png) | ![Handoff Streaming](../screenshots/authenticated/step_264_shot_1_chat_handoff_browsing_live_1440.png) | ![Minimized Pocket](../screenshots/authenticated/step_378_shot_1_handoff_minimized_chip_1440.png) | ![Expanded Handoff](../screenshots/authenticated/step_268_shot_1_chat_handoff_pill_expanded_1440.png) |

---

### 3.5 Projects, Hark Sites & Hark Card (Lead Bank + Stripe Issuing + Vault)
* **Projects (`/project/<uuid>`):** Dedicated drawer with active glass selection highlight, `"Working"` spinner pill, and sidebar `•` unread indicator. Long outputs show `Open summary` cards (`step_371_shot_1`).
* **Hark Sites (`/site/:projectId` -> `hark.site`):** Verified live via `Pomodoro Timer` (`outputs/step_704.json`): `website_coding_agent` validates generated apps across **3 viewports** (`375px`, `768px`, `1280px`; `checksRun: 29`), renders preview thumbnails (`/api/project/{id}/preview.png`), and embeds **`https://hark.site/s/{projectId}/index.html?pt={signedToken}`** inside `/site/:projectId` with `hark:hello`/`hark:allow`/`hark:press` `postMessage` interactive actions!
* **Hark Card & Vault (`/settings/connected-cards/*`, `DCk093__.js`, `DPheo7jj.js`, `BZMtur2_.js`):**
  * **Issuance & JIT Funding:** Visa prepaid debit issued by **Lead Bank**, **Stripe** money transmission, funds held at **Fifth Third Bank N.A.** Pulls exact checkout amount JIT from linked bank/debit card and generates **unique merchant-isolated virtual card numbers**.
  * **PCI-Isolated Stripe Elements UI:** Uploads KYC docs to `https://files.stripe.com/v1/files`, calls `stripe.createEphemeralKeyNonce({ issuingCard })` via `harkCard.testCard.key`, and renders `issuingCardNumberDisplay` / `ExpiryDisplay` / `CvcDisplay` inside Stripe frames + digit-rolling cashback reel (`El`/`yl`).
  * **5% Cashback Caps (Rewards Terms PDF `2026-11-13`):** Free: `$0` | Hark Pro² (`$20/mo`): `$1,000`/mo (`$50` rewards) | Hark Pro³ (`$100/mo`): `$5,000`/mo (`$250` rewards) | Hark Pro⁴ (`$200/mo`): `$10,000`/mo (`$500` rewards), excluding MCC cash equivalents/gambling/securities/taxes/rent, with manual redemption & `24h` post-change security hold.

| Wallet 3D Card (`Dxlbimax.glb`) | `Add a new card` Form (`1440×900`) | Project `Summary` `•••` Actions | `website_coding_agent` Settled Card (`Pomodoro Timer`) | Live `/site/:id` `hark.site` Preview |
| :---: | :---: | :---: | :---: | :---: |
| ![Wallet 3D Card](../screenshots/authenticated/step_240_shot_4_settings_wallet_1440.png) | ![Add Card Form](../screenshots/authenticated/step_425_shot_1_wallet_add_card_clean_1440.png) | ![Summary Actions](../screenshots/authenticated/step_371_shot_1_project_summary_actions_1440.png) | ![Pomodoro Settled](../screenshots/authenticated/step_676_pomodoro_settled_1440.png) | ![Pomodoro Site](../screenshots/authenticated/step_701_shot_1_pomodoro_site_tab60_1440.png) |

---

## 4. Connectors, MCP Servers, Consumer Logins & Vault Architecture

### 4.1 `/settings/connected-accounts` Catalog & Tabs (`C7PsEEOP.js`, `Pb9MH6jc.js`)
* **UI Layout:** Segmented pill toggle `?tab=my-accounts|suggested` (`Connected` shows `"Loading connections..."` -> `"Nothing connected yet"`, plus saved logins, shared org MCP servers, and custom API keys). Notice there is **no** in-page search box on `/settings/connected-accounts`.
* **All 36 Visible `Suggested` Integrations:**
  1. **Workspace & Dev (8):** `Google` (*Gmail, Calendar, Drive*), `Microsoft 365` (*Outlook, Calendar, OneDrive*), `Slack`, `GitHub`, `Atlassian`, `Linear`, `LinkedIn`, `Notion`
  2. **Retail & Delivery (8):** `Amazon`, `Target`, `Walmart`, `Costco`, `eBay`, `DoorDash`, `Uber Eats`, `Instacart`
  3. **Dining, Travel & Rides (10):** `OpenTable`, `Resy`, `United Airlines`, `Delta Air Lines`, `American Airlines`, `Southwest Airlines`, `Airbnb`, `Expedia`, `Booking.com`, `Lyft`
  4. **Utilities & Telecom (5):** `PG&E`, `Comcast Xfinity`, `AT&T`, `T-Mobile`, `Verizon`
  5. **Media & Finance (5):** `Netflix`, `Spotify`, `Ramp`, `PayPal`, `Venmo`
* **Registry-Defined Hidden / Enterprise Providers (`Pb9MH6jc.js`):** `Apple Account` (`icloud` CalDAV + `standard_mailbox` shown when `/api/mailboxes` `enabled: true`), `Greenhouse` (`greenhouse`, `disabled: true`), `Custom API Keys` (`/settings/connected-accounts/api-keys/:service`), and `Organization MCP Servers` (`/api/connectors/organization-mcp-servers`).

### 4.2 Hark's 4 Connector Mechanisms & Manual `Add login` Flow
Clicking `Connect` branches cleanly based on provider type:
1. **Mechanism A — OAuth 2.0 / Social / GitHub App (`POST /trpc/connectors.linkSession.create`, `auth.hark.com`):**
   * **Google (`google`):** `betterAuthMode: "social"`, `scopesAtomic: true`, 9 scopes (`userinfo.*`, `gmail.modify`, `drive`, `calendar`, `spreadsheets`, `contacts`, `directory.readonly`), `placeholderEnv: ["GOOGLE_TOKEN", "GOOGLE_WORKSPACE_CLI_TOKEN"]`.
   * **Microsoft 365 (`microsoft`):** `betterAuthMode: "social"`, 12 Graph scopes (`Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite`, `Files.ReadWrite.All`, `Tasks.ReadWrite`, etc.).
   * **Atlassian (`jira`):** `betterAuthMode: "generic_oauth"`, `scopesAtomic: true`, `auth.atlassian.com/authorize?audience=api.atlassian.com&prompt=consent`, 20 Jira + Confluence scopes.
   * **GitHub (`github`), Slack (`slack`), Linear (`linear`), Ramp (`ramp`):** GitHub installs `https://github.com/apps/hark/installations/new`; Slack/Linear redirect to `auth.hark.com/api/auth/.../callback/*`. Slack tokens are **AWS KMS AES-256** encrypted; raw Slack events purge within **30 minutes**.
2. **Mechanism B — Consumer Web Handoff + `"Secured by hark"` Card + `Add login` (`/settings/connected-accounts/add-login`):**
   * Clicking `Notion`, `Amazon`, `DoorDash`, or `Netflix` switches to `/chat`, posts `"Sign me into <Site>"` (`origin: "settings_connect"`), launches parallel **Kernel** persistent-profile cloud browsers (`POST /api/kernel-profile/delete`), surfaces `• Action Required` & brand pills, and opens the light-frosted **`Secured by hark`** inline login modal (`step_340_shot_1`, `step_487_shot_1`).
   * **Manual `/settings/connected-accounts/add-login` (`step_479_shot_2`, `step_481_shot_1`):** `Website`, `Sign-in method` dropdown (**`Google`**, **`Microsoft`**, **`Password (direct)`**), `Email`, `Password`, `Label (optional)`, backed by `/api/managed-credentials`.
3. **Mechanism C — Custom API Keys (`ClPfieDK.js`):** `/api/connectors/custom` (`service`, `host`, vault `secretId`).
4. **Mechanism D — Organization MCP Servers & Cross-Origin Vault Reveal (`CtZkvLYN.js`, `BHIk8ush.js`):**
   * Enterprise `/api/connectors/organization-mcp-servers/sign-in` (`{name, returnPath}`) + `mcp_tool_approval` in-chat Approve/Decline checkpoints (matching Hark Greenhouse Deployment Engineer specs).
   * Viewing secrets loads cross-origin **`vault.hark.com/reveal`** inside an isolated `<iframe>` (`ready`, `step_up`, `passed`, `copy_refused` over `window.postMessage`) so plaintext secrets never enter main React state.

| `Connected` Tab State (`1440×900`) | Manual `Add login` Page | `Sign-in method` Dropdown | `Notion` Connect Handoff Pill | `Secured by hark` Inline Card |
| :---: | :---: | :---: | :---: | :---: |
| ![Connected Tab](../screenshots/authenticated/step_485_shot_1_phase1_connections_connected_1440.png) | ![Add Login](../screenshots/authenticated/step_479_shot_2_phase1_add_login_1440.png) | ![Sign-in Dropdown](../screenshots/authenticated/step_481_shot_1_phase1_add_login_method_dropdown_1440.png) | ![Notion Connect](../screenshots/authenticated/step_487_shot_1_phase1_notion_connect_1440.png) | ![Amazon Secured Card](../screenshots/authenticated/step_340_shot_1_signin_amazon_secure_modal_1440.png) |

---

## 5. Chat, Texting, Voice Dictation, Tool-Calling & Presence Infrastructure

### 5.1 Real-Time SSE Multiplexing, Presence & Notification Suppression
* **SharedWorker (`worker-CCf1w_RR.js`, `"hark-connections"`) + `BroadcastChannel("hark-account")`:**
  * Multiplexes `/api/sync/conversation?conversationId=<id>&v=2&manager=<id>&mode=<mode>&ids=1&beat=5` + `/api/user/events?manager=<id>&mode=<mode>&ping=1&beat=5&notify=<installId>&nv=1` (long-poll fallback `/api/sync/poll`, `/api/user/events/poll` honoring `X-Hark-Refusal`).
  * `DEON0ACm.js` enforces monotonic `patchSeq` + `5000ms` echo timers (`expectEcho`) + `30s` throttled gap recovery.
* **Cross-Device Notification Suppression (`main-DH2a0OMy.js`, `Cc_WpQ4v.js`, `8jVEtbbz.js`):**
  * Web tabs renew `PUT /api/presence/sessions/{id}` (`{platform: "web"}`) and retire on focus loss (`DELETE .../sessions/{id}?reason=focus_loss`), while `Am` heartbeats `POST /api/devices/{installId}/live` every `30s` only on the active tab so mobile push alerts are suppressed when desktop is focused (`plugin:hark-push|remove_notifications` in the Tauri shell).

### 5.2 Event-Sourced Patch Store, Tools, iMessage/RCS, Uploads & Dictation
* **Immutable `snapshot` + `patches` Store (`DpcEXolP.js`):** Operations cover `entry_add`, `message_update`, `tool_add/update`, `window_update`, `ask_update`, `panel_add/update/remove` (`cursorLive: true`), `request_update`, `order_action_update`, `call_plan_update`, `direct_call_update`, `proactive_task_upsert/remove`, and `active_activity_set`.
* **Complete Tool Renderers (`RrI2Uus6.js`, `CqWRDnJF.js`, `BxzrqlcI.js`):**
  * `web_search` / `image_search` (`3` skeleton rows -> staggered favicon list), `web_fetch` (`>=120 chars/sec` stream), `write_file`, `memory`, `image_generation` (procedural halftone canvas), `website_coding_agent` / `publish_website` (`/site/:id` + `site_comments`), `research` / `run_wide_research` (10-row live table + `output.csv`), `phone_call` / `call_plan` / `meeting_live` (LiveKit SIP `hark` vs `callee` audio meters), `skill` (`skill_proposal` diff card), and `deferred_tool`.
  * *Naming Note on "Specialties":* Public/third-party summaries sometimes call automated workflows "Specialties"; inside `hark.com` itself there is no literal `/specialties` route—those capabilities map to **`/settings/skills`** (`/shared-skills`), **`/settings/scheduled-tasks`**, and **`pattern_suggestion`** cards.
* **iMessage / RCS / SMS & Channel Bindings (`DPheo7jj.js`, `CtZkvLYN.js`, `sVP8xXkg.js`):**
  * `IMESSAGE_CHAT_STACK` groups consecutive `"text"` messages within **5 hours** (`18e6` ms) into foldable `imessage-stack:${id}` stacks (`SMS`/`RCS`/iMessage). Backed by `/api/phone/*` (`connect-proven`, `verify-start`, `verify-submit`, `2s` `/phone/status` poll) and `/api/channel-bindings/*` (`linq` **[Inferred: Linq iMessage/RCS gateway]**, `slack`, `telegram`).
* **Presigned S3 Uploads & 24kHz AudioWorklet Dictation (`CnBvQBvA.js`, `DLqDArdn.js`):**
  * Files convert HEIC/HEIF -> `POST /api/files/upload/{convId}/presign` -> direct S3 `PUT` -> `POST /api/files/{convId}/{attachmentId}/finalize`.
  * Dictation runs `/worklets/audio-capture-processor.js` (`2048`-sample mono frames linearly resampled to **`24000 Hz` `Int16Array` PCM**) over WebSocket `/api/dictation/stream?v=2`.
* **Polyglot Backend Stack (`DDbkAms0.js`, `fmwp7HQ2.js`, `CtZkvLYN.js`):**
  * **Go:** Agent harness & REST BFF (`services/agent/internal/accountpolicy`, `GoApiError`, AWS EKS + KMS + Vault)
  * **TypeScript:** React Vite SPA, `PanelKit` + `Sucrase` TSX compiler, and `${window.location.origin}/trpc` (`user.me`, `personalization.getPreferences`, `connectors.linkSession.create`)
  * **Python:** Realtime voice & CUA RL (`services/realtime/agent/src/bridge/tool_rules.py` on Ray + microVMs)

```mermaid
flowchart LR
  subgraph Client["Client (Web / Tauri Mac+Win / iOS / Android)"]
    Sky["WebGL Sky (#sky-root) or [data-native-sky] Metal"]
    Worker["SharedWorker (hark-connections) + BroadcastChannel"]
    Store["Patch-Projection Store + 30s Device Presence"]
    Panels["origin=null CSP Iframe (Sucrase TSX + PanelKit + RNSVG)"]
    HandoffCanvas["AAW Canvas (Binary WebP Tiles SSE) + 46px Pocket"]
    VaultFrame["Cross-Origin Vault Frame (vaultUrl/reveal) + Stripe Elements"]
  end

  subgraph BFF["Hark BFF Layer (Go REST /api/* + TypeScript /trpc + Auth)"]
    Sync["SSE Sync (/api/sync/conversation, /api/user/events, /api/liveview/events)"]
    Conns["Connectors & MCP (/api/connectors, /organization-mcp-servers, /mailboxes)"]
    CardsAPI["Cards & Tasks (/api/home/cards, /api/panel/*, /api/scheduled-tasks)"]
    VaultAPI["Secrets & Finance (/api/secrets, /hark-card/*, /api/files/upload/*/presign)"]
  end

  subgraph Cloud["Agent Harness & Execution Cloud (AWS EKS + Ray + MicroVMs)"]
    Harness["Agent Harness + Tool Registry (25+ tools, MCP, HITL checkpoints)"]
    HandoffVM["Handoff2 Cloud Browsers (Kernel profiles, up to 6 concurrent)"]
    MsgBus["Phone/iMessage/RCS (channelBindings) + AWS KMS + Stripe Issuing"]
  end

  Sky --> CardsAPI
  Worker <--> Sync
  Worker --> Store
  Store --> HandoffCanvas
  Panels <-->|"postMessage + widget-styles"| CardsAPI
  VaultFrame <-->|"postMessage / Nonce"| VaultAPI
  BFF <--> Harness
  Harness <--> HandoffVM
  Harness <--> MsgBus
  Conns --> Harness
```

---

## 6. Complete Verified Settings, Security, Scheduled Tasks & Download Routes

Visited and verified live across `https://hark.com` (`main-DH2a0OMy.js` router `@1018500` & `DLRR1Bc3.js`):
* **Account & Workspace Settings:** `/settings` (`Search settings`, `hark pro` Upgrade card), `/settings/usage`, `/plans`, `/settings/profile`, `/settings/profile/email`, `/settings/profile/phone`, `/settings/connected-accounts` (`add-login`, `logins/:id`, `api-keys/:service`), `/settings/connected-cards` (`add`, `:secretId`, `hark-card/*`), `/settings/scheduled-tasks` + `/:taskId` (`GET /api/scheduled-tasks`), `/settings/skills` + `/:skillId`, `/settings/sites` + `/:projectId` (org/site routes redirect cleanly to `/settings` on personal plans).
* **Preferences, Security & Help:** `/settings/system-preferences` (`theme`, `language` with **30 locales**, `data` Memory/Export/Delete), `/settings/security` & `/settings/security/sessions` (`"Chrome on macOS · San Jose, US · Active now"`), `/settings/help/report` (`Bug` / `Other` + `Add attachment`), `/settings/help/about` (`Terms`, `Contact Us`, `Privacy Policy`, `Cookie Preferences`), and `/settings/this-mac` (Mac desktop only).
* **Public Entry, Rooms & Downloads:** `/download` (`https://assets.hark.com/desktop/stable/Hark.dmg`, App Store `id6772362941`, Play Store `com.hark.android`, scannable QR code) and `/rooms` (redirects to `/chat` on web when no room token is active).

| Scheduled Tasks (`1 scheduled task`) | Task Detail (`/scheduled-tasks/:id`) | `App Language` (`30` Locales) | Security `Sessions` | `Submit Feedback` | `/download` (`.dmg` + Mobile QR) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| ![Scheduled Tasks](../screenshots/authenticated/step_596_shot_4_phase2_scheduled_tasks_populated_1440.png) | ![Task Detail](../screenshots/authenticated/step_598_shot_1_phase2_scheduled_task_detail_1440.png) | ![App Language](../screenshots/authenticated/step_546_shot_2_phase2_settings_language_1440.png) | Security Sessions _(left out of this copy: it showed the account's email address or sign-in sessions)_ | ![Feedback Form](../screenshots/authenticated/step_553_shot_2_phase2_settings_feedback_modal_1440.png) | ![Download Page](../screenshots/authenticated/step_481_shot_13_phase1_download_1440.png) |

---

## 7. Cross-Platform & Responsive Matrix (Desktop, Tablet, Mobile & Native Apps)

| Surface / Breakpoint | Layout & Shell Hooks | Observed Adaptations & Notes |
| :--- | :--- | :--- |
| **Desktop Web (`1440×900`) + Tauri Mac/Win (`Hark.dmg`)** | Dual-pane when `Home` expanded (`~360px` Home sidebar + wide Chat) or full-screen `Home`; vertical ambient clock when collapsed. `:root[data-host=mac]` offsets top-left controls `left: calc(92px / var(--hark-page-zoom, 1))`, snaps button transitions to `0s` (`83ms` Windows), and `[data-native-sky]` lets native wallpaper pass through. | `@media` breakpoints: `1024px`, `1023px`, `768px`, `658px`, `600px`, `480px` + `1.5dppx`, `pointer: fine/coarse`, `prefers-reduced-motion: reduce`. Community repo `MidnightLabDev/desk-for-hark` is a third-party Tauri wrapper around `app.hark.com`. |
| **Tablet (`768×1024` Web & iPadOS)** | Expanding `Home` creates a ~50/50 split (`~384px` + `~384px`) with `[ Chat \| Projects ]` centered over Chat; Native iPad floats a centered `~440px` column over sky margins. | Auth `/login` hides the `769:984` left photo card below `1060px` width or `693px` height. |
| **Mobile Web (`390×844`)** | Top bar keeps `[ Home \| Chat \| Projects ]` between `Search` and `Avatar`. Both Light and Dark themes render full-width frosted Home Panels & composer cleanly. *(Observed Hark CSS bugs: leaving `?home=open` active while resizing down clips top-right avatar slightly; `/verify-age` & `Add card` Country `<select>` arrows double up with custom chevrons.)* | Landing `/pricing` converts 3-column desktop grid to a mobile pill tab switcher (`hark pro \| pro² \| pro³`). |
| **Native iOS (`id6772362941`, v3.5.0, Swift) & Android (`com.hark.android`)** | Exact visual parity with web Light/Day sky capsule `[ Home \| Chat \| Projects ]`, `Message Hark` composer (`+`, `🎤`), inline checkout cards, Weather/Calendar/Strava/Mail Panels, and Projects list. | **iOS v3.5.0** bridges **Reminders, Calendar, Health, Contacts, Photos, Location, and Home**. **Android (500K+ installs)** matches every Web/iOS screen. |

| Tablet Split (`768×1024`) | Mobile Web Light Mode (`390×844`) | Native Mobile Checkout (`VISA •••• 8362`) | Native Mobile Panels (`Mail` + `Strava`) | Native Mobile Projects | Native iPad (`440px` Column) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| ![Tablet Split](../screenshots/authenticated/step_266_shot_3_chat_populated_768.png) | ![Mobile Light Chat](../screenshots/authenticated/step_497_shot_5_phase1_light_home_390.png) | ![Native Mobile Checkout](../screenshots/mobile_stores/step_19_shot_3_playstore_zoom_3.png) | ![Native Mobile Panels](../screenshots/mobile_stores/step_19_shot_5_playstore_zoom_5.png) | ![Native Mobile Projects](../screenshots/mobile_stores/step_19_shot_6_playstore_zoom_6.png) | ![Native iPad](../screenshots/mobile_stores/step_9_shot_1_appstore_ipad_gallery_1.png) |

---

## 8. Copyable CSS, HTML, PanelKit & Replication Starter Kit

```html
<div id="sky-root">
  <canvas id="gl"></canvas>
  <div id="sky-placeholder"></div>
</div>

<div class="app-shell">
  <header class="top-bar">
    <div class="top-left">
      <button class="icon-pill" aria-label="Toggle Home">⌂</button>
      <button class="icon-pill" aria-label="Search">🔍</button>
    </div>
    <nav class="segmented-capsule" role="tablist">
      <button class="seg-tab" data-active="false">Home</button>
      <button class="seg-tab" data-active="true">Chat</button>
      <button class="seg-tab" data-active="false">Projects</button>
    </nav>
    <button class="avatar-pill" aria-label="Settings">AJ</button>
  </header>

  <main class="workspace-grid" data-home-open="true">
    <aside class="home-column">
      <article class="action-card">
        <button class="keycap-verb">Request</button>
        <span class="action-text">an invitation to Hark Card</span>
      </article>
      <section class="panel-card">
        <!-- Zero-network Sucrase/react-native-web sandboxed iframe + static cache -->
        <iframe title="Panel" sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="..."></iframe>
      </section>
      <button class="create-panel-btn">+ Create a new panel</button>
    </aside>

    <section class="chat-column">
      <div class="thread-scroll">
        <div class="bubble-agent">Hey, I'm ready to help.</div>
        <div class="bubble-user-wrap">
          <div class="bubble-user">Check the 5-day forecast & market pulse.</div>
          <span class="read-receipt">✓ Read</span>
        </div>
        <div class="table-ornament-group">
          <div class="table-card"><!-- Markdown / Data Table --></div>
          <div class="bubble-agent table-ornament-bubble">Bring an umbrella Tuesday & Wednesday.</div>
        </div>
        <div class="handoff-frame">
          <canvas data-live-view="true"></canvas>
          <div class="handoff-controls">
            <button class="circle-btn" aria-label="Minimize">⤡</button>
            <button class="circle-btn" aria-label="Stop">×</button>
          </div>
        </div>
        <span class="status-pill-shimmer">Reading a page</span>
      </div>

      <div class="composer-row">
        <button class="pocket-lens" data-needs-input="true" aria-label="Open activity">
          <canvas data-live-view="true"></canvas>
          <span class="pocket-cone-icon">▲</span>
        </button>
        <form class="composer-pill">
          <input type="text" placeholder="Message..." />
          <button type="button" class="icon-ghost">+</button>
          <button type="button" class="icon-ghost" data-recording="false">🎤</button>
        </form>
      </div>
    </section>
  </main>
</div>
```

```css
@property --continuous-fill { syntax: "*"; inherits: false; initial-value: rgba(29, 29, 31, 0.7); }
@property --continuous-stroke { syntax: "*"; inherits: false; initial-value: rgba(245, 245, 247, 0.14); }

:root {
  --mode-ease: cubic-bezier(0.45, 0, 0.55, 1);
  --mode-dur: 0.8s;
  --text-primary: rgb(245, 245, 247);
  --text-secondary: rgba(245, 245, 247, 0.5);
  --fill-primary: rgb(245, 245, 247);
  --fill-primary-on: rgb(29, 29, 31);
  --bubble-user-bg: rgba(29, 29, 31, 0.30);
  --bubble-agent-bg: rgba(29, 29, 31, 0.70);
  --composer-bg: rgba(29, 29, 31, 0.618);
  --accent-glass-bg: rgba(58, 58, 62, 0.60);
  --stroke-primary: rgba(245, 245, 247, 0.14);
  --stroke-composer: rgba(29, 29, 31, 0.50);
  --system-orange: #FF4D00;
  --font-editorial: "Hark Serif", "Newsreader", Georgia, serif;
  --font-ui: "GT Standard L", "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
  --font-mono: "GT Standard Mono", "JetBrains Mono", ui-monospace, monospace;
  --font-sans: var(--font-ui);
  --font-serif: var(--font-editorial);
}

.theme-light {
  --text-primary: rgb(29, 29, 31);
  --text-secondary: rgba(29, 29, 31, 0.50);
  --fill-primary: rgb(29, 29, 31);
  --fill-primary-on: rgb(249, 249, 250);
  --bubble-user-bg: rgba(255, 255, 255, 0.30);
  --bubble-agent-bg: rgba(255, 255, 255, 0.98);
  --composer-bg: rgba(255, 255, 255, 0.55);
  --accent-glass-bg: rgba(255, 255, 255, 0.45);
  --stroke-primary: rgba(29, 29, 31, 0.14);
  --stroke-composer: rgba(245, 245, 247, 0.50);
}

#sky-root {
  position: fixed; inset: 0; height: 100dvh; z-index: -1; contain: paint;
  background: linear-gradient(180deg, #1b2447 0%, #29355c 60%, #374369 100%);
}
.theme-light #sky-root {
  background: linear-gradient(180deg, #6f93c1 0%, #9cb9db 55%, #d9e4ef 100%);
}

.segmented-capsule {
  display: inline-flex; height: 44px; padding: 2px; border-radius: 9999px;
  background: var(--composer-bg); backdrop-filter: blur(50px);
  border: 1px solid var(--stroke-primary);
}
.seg-tab[data-active="true"] {
  background: var(--fill-primary); color: var(--fill-primary-on);
  border-radius: 9999px; padding: 0 20px; font-weight: 500;
}

.composer-pill {
  display: flex; align-items: center; min-height: 48px; padding: 8px 16px;
  border-radius: 24px; background: var(--composer-bg); backdrop-filter: blur(50px);
  border: 1px solid var(--stroke-composer);
  transition: color var(--mode-dur) var(--mode-ease), height 0.715s cubic-bezier(.3, .7, .35, 1) 0.13s;
}

.bubble-agent, .bubble-user {
  border-radius: 24px; padding: 14.5px 16px;
  max-width: min(85%, min(424px, calc(100vw - 120px)));
  font: 400 15px/19px var(--font-sans); color: var(--text-primary);
  backdrop-filter: blur(50px); -webkit-backdrop-filter: blur(50px);
}
.bubble-agent { background: var(--bubble-agent-bg); align-self: flex-start; }
.bubble-user  { background: var(--bubble-user-bg);  align-self: flex-end; }
.read-receipt { display: block; text-align: right; font-size: 12px; color: var(--text-secondary); margin-top: 2px; }

/* Ornate Table + Overlapping Bottom-Left Comment Bubble (_2x9hjr2) */
.table-ornament-bubble {
  position: relative; z-index: 1; margin-top: -16px; margin-left: 16px;
  box-shadow: 0 8px 40px #1d1d1f1f;
}

/* Shimmer Status Pill + Keycap Action Card */
.status-pill-shimmer {
  position: relative; overflow: hidden; display: inline-flex; align-items: center;
  height: 48px; padding: 0 16px; border-radius: 9999px;
  background: var(--fill-primary); color: var(--fill-primary-on); font: 400 14px/18px var(--font-sans);
}
.action-card { display: flex; align-items: center; gap: 10px; padding: 14px 16px; border-radius: 24px; background: var(--bubble-agent-bg); border: 1px solid var(--stroke-primary); }
.keycap-verb { padding: 8px 10px; border-radius: 8px; background: var(--accent-glass-bg); border: 1px solid var(--stroke-primary); color: var(--text-primary); font-weight: 500; font-size: 13px; }

/* 46px Pocket Lens with Burnt Orange Alert Ring (BB8v4PSk.css) */
.pocket-lens {
  position: relative; width: 46px; height: 46px; border-radius: 9999px; overflow: hidden;
  background: var(--composer-bg); backdrop-filter: blur(50px); box-shadow: 0 8px 40px #1d1d1f1f;
}
.pocket-lens[data-needs-input="true"]::after {
  content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
  background: color-mix(in srgb, var(--system-orange) 30%, transparent);
  mix-blend-mode: plus-lighter;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--system-orange) 80%, transparent);
}
```

### Replication Stack ("Same Infra Pattern as Hark") — Full Specs in Companion Engineering Doc
For PostgreSQL DDL (`conversation_patches` monotonic seq), Redis SSE fan-out, Chromium CDP `64×64` WebP tile-differ, L7 MITM detokenizing proxy, `PanelKit` 2-stage AST compiler/scheduler, GLSL sky shader, squircle math, and full REST/tRPC route catalog, see **[hark_engineering_implementation_spec.md](hark_engineering_implementation_spec.md)**.

* **BFF & Event-Sourced Sync:** Go/TypeScript BFF emitting SSE `snapshot` + monotonic `patches` (`entry_add`, `tool_add`, `panel_add`) over a `SharedWorker` with `30s` active-tab `/devices/{id}/live` presence arbitration.
* **Connectors, MCPs, iMessage & Vault:** OAuth 2.1/Better Auth (`AWS KMS AES-256` encrypted + 30-min event purge), Streamable HTTP org/custom MCPs with `mcp_tool_approval` HITL checkpoints, cross-origin `vault/reveal` `postMessage` iframe, persistent **Kernel**/MicroVM profiles + default-deny L7 detokenizing outbound proxy, and Stripe Issuing single-merchant virtual cards.
* **Zero-Network Generative Panels & Binary Tile Handoff:** Client-transpiled `Sucrase` + `react-native-web` + `react-native-svg` inside `origin="null"` `connect-src 'none'` iframe + inert static cache, plus SSE binary WebP keyframe/dirty-tile/scroll-delta canvas streaming.

---

## 9. Complete Onboarding Blueprint: Same as Hark + "Better Than Hark"

### 9.1 Exact Hark Onboarding Flow Observed Live

| Step | Route / Surface | Observed UX & Copy | Screenshot |
| :--- | :--- | :--- | :---: |
| **1. Split-Screen Entry** | `/login` & `/framed-sign-in` | Portrait card (`769:984`, `24px` radius) + macOS `.dmg` banner + `hark pro` header + Google/Apple OAuth + Email/Phone + `"Start texting in Messages"`. Zero paywall on Free tier. | ![Login Split](../screenshots/public/step_74_shot_1_desktop_login_1440.png) |
| **2. Mandatory Age Gate** | `/verify-age` | `"When is your birthday? — We only ask this to verify you’re old enough to use Hark."` 3 `<select>` pills (`Month`, `Day`, `Year`) + `Continue`. | ![Verify Age Desktop](../screenshots/onboarding/step_167_shot_1_verify_age_desktop_1440.png) |
| **3. Conversational First-Run** | `/chat` | Immediate ambient sky (no wall of settings). 3 warm bubbles personalized by name + `"Sign in to Google"` pill + rotating prompt with `↺` cycler. | ![Chat Welcome](../screenshots/authenticated/step_191_shot_1_chat_welcome_desktop_1440.png) |
| **4. Progressive Home Cards** | `Home` Sidebar (`?home=open`) | Onboarding actions live inside `Home`: **SMS card**, **Keycap Action Buttons** (`Request Hark Card`, `Show launch video`), **Google Email**, **Weather**, and **Create a new panel**. | ![Home Onboarding](../screenshots/authenticated/step_201_shot_2_home_expanded_desktop_1440.png) |
| **5. Vault & Consumer Logins** | Connections + Chat | Consumer connectors (`Amazon`, `DoorDash`, `Netflix`, `Notion`) launch parallel Handoff + `"Secured by hark"` modals; manual `/add-login` supports Google/Microsoft/Password. | ![Verify Age Mobile](../screenshots/onboarding/step_167_shot_2_verify_age_mobile_390.png) |
| **6. Just-in-Time Tab Education** | `/projects/new` | First click on `Projects` opens a full-screen editorial serif prompt explaining long-horizon projects before showing the composer. | ![Projects Interstitial](../screenshots/authenticated/step_193_shot_1_projects_settled_desktop_1440.png) |

### 9.2 Upgrades to Make Your Agent "Better Than Hark"
1. **Interactive `Take Over` Mode on Handoff Canvas:** Since Hark's `<canvas data-live-view>` is strictly passive, adding a real interactive **`Take Over`** button (VNC/CDP pointer forwarding for 30s on CAPTCHAs/2FA) removes the biggest real-world failure point.
2. **User-Configurable Custom MCP Servers in Personal Settings:** Hark limits MCP servers to enterprise orgs (`/shared-mcps` / `organization-mcp-servers`); exposing a clean *"Add Custom MCP Server (URL + OAuth 2.1)"* modal inside personal `Connections` unlocks power users immediately.
3. **Read-Only Progressive OAuth Trial:** Let new users test read-only Calendar/Receipts first rather than requesting full `gmail.modify` + `drive` write scopes on day zero.
4. **Visible Usage Ring Inside Avatar Popover & Inline Panel Customize:** Put usage caps (`harkTokens`) calmly in the avatar menu rather than burying them in `/settings/usage`, and add an inline `Customize` chip on every Home Panel header.
5. **Threaded Sub-Replies + Clean `<select>` Chevrons (`appearance: none`):** Collapse long multi-step tool chains inside Chat and suppress native browser `<select>` arrows so mobile pickers stay spotless.

---

## 10. Complete Staged Screenshot Archive (`286` Verified PNGs)

All `286` verified screenshots (`203` authenticated, `2` onboarding, `37` public, `44` mobile store captures) are staged inside this conversation directory alongside the deep technical spec [hark_engineering_implementation_spec.md](hark_engineering_implementation_spec.md):
* **Authenticated Web App (`Home`, Light & Dark Modes, `Market & Tech Pulse` Chart Panel, News/Weather/Image Gen/Scheduled Tasks, `Pomodoro Timer` `website_coding_agent` & `/site/:id`, `Handoff`, `Pocket`, `Search`, `Connections`, `Add login`, `Consumer Vault`, `Wallet`, `Projects`, `Settings`):** `../screenshots/authenticated/`
* **Onboarding Age Gates (`/verify-age` Desktop & Mobile):** `../screenshots/onboarding/`
* **Public Showcase, Pricing, Security, Login & Marketing Cards:** `../screenshots/public/`
* **Native App Store (iPhone & iPad) + Google Play (Android) Galleries:** `../screenshots/mobile_stores/`
