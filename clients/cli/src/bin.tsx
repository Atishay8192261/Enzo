#!/usr/bin/env bun
import { GatewayClient } from "@enzo/sdk";
import { createCliRenderer } from "@opentui/core";
import { createRoot } from "@opentui/react";
import { App } from "./App.tsx";
import { clipboard } from "./clipboard.ts";
import { fileMemory } from "./memory.ts";

// Set by the release build (`bun build --define ENZO_VERSION=…`); "dev" when run from source.
declare const ENZO_VERSION: string | undefined;
if (process.argv.includes("--version")) {
  console.log(`enzo-tui ${typeof ENZO_VERSION === "string" ? ENZO_VERSION : "dev"}`);
  process.exit(0);
}

const version = typeof ENZO_VERSION === "string" ? ENZO_VERSION : "dev";
// `enzo` starts a fresh chat; `enzo --continue` reopens the last one (#57).
const start = process.argv.includes("--continue") || process.argv.includes("-c") ? "last" : "fresh";
// `enzo setup` runs the guided setup again; the first `enzo` runs it by itself (ADR 0048).
const setup = process.argv.includes("--setup") ? "now" : "auto";
const baseUrl = process.env.ENZO_GATEWAY_URL ?? "http://127.0.0.1:8787";
const token = process.env.ENZO_API_TOKEN;
const client = new GatewayClient({ baseUrl, ...(token ? { token } : {}) });
// Ctrl+C belongs to the app: it clears the input, copies a selection, or quits when empty.
const renderer = await createCliRenderer({ exitOnCtrlC: false });
// Code 75 after an update from the app: the launcher starts it again on the new Enzo.
const quit = (code = 0) => {
  renderer.destroy();
  process.exit(code);
};
createRoot(renderer).render(
  <App
    client={client}
    memory={fileMemory()}
    onQuit={quit}
    copy={clipboard(renderer)}
    version={version}
    gatewayUrl={baseUrl}
    start={start}
    setup={setup}
  />,
);
