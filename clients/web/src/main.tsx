import { GatewayClient } from "@enzo/sdk";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";
import { apply, load } from "./appearance.ts";
import "./themes.css";
import "./App.css";

apply(load()); // before the first paint: never a flash of the wrong theme

const root = document.getElementById("root");
if (!root) throw new Error("#root element missing from index.html");

createRoot(root).render(
  <StrictMode>
    <App client={new GatewayClient({ baseUrl: "/api" })} />
  </StrictMode>,
);
