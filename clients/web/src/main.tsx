import { GatewayClient } from "@enzo/sdk";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";
import { apply, load } from "./appearance.ts";
import { registerInstall } from "./install.ts";
import "./look.css";
import "./App.css";
import "./shell.css";
import "./home.css";
import "./chat.css";
import "./lens.css";
import "./firstrun.css";

apply(load()); // before the first paint: never a flash of the wrong theme

const root = document.getElementById("root");
if (!root) throw new Error("#root element missing from index.html");

createRoot(root).render(
  <StrictMode>
    <App client={new GatewayClient({ baseUrl: "/api" })} />
  </StrictMode>,
);

// Installable on a phone's home screen (ADR 0083); never in development, where Vite serves.
if (import.meta.env.PROD) void registerInstall();
