import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const gateway = process.env.ENZO_GATEWAY_URL ?? "http://127.0.0.1:8787";

/** Fontsource names each font twice: woff2, and woff for browsers from before 2018, which cannot
 * run Enzo's web app anyway. Without the second, its files stay out of the build. */
const woff2Only = {
  postcssPlugin: "woff2-only",
  Declaration: {
    src: (decl: { value: string }) => {
      const value = decl.value.replace(/,\s*url\([^)]*\.woff\)\s*format\(["']?woff["']?\)/g, "");
      if (value !== decl.value) decl.value = value;
    },
  },
};

export default defineConfig({
  plugins: [react()],
  css: { postcss: { plugins: [woff2Only] } },
  server: {
    // Same-origin in dev: /api/* is forwarded to the gateway, so no CORS is needed.
    proxy: { "/api": { target: gateway, rewrite: (p) => p.replace(/^\/api/, "") } },
  },
  test: { environment: "jsdom", setupFiles: ["./src/inert.setup.ts"] },
});
