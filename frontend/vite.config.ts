/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The bridge serves the built UI in production. In dev, Vite proxies /api to a bridge
// started with e.g. `trex-gui --demo --host 127.0.0.1 --port 8765 --no-browser`.
const BRIDGE = process.env.TREX_GUI_BRIDGE ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": { target: BRIDGE, ws: true } },
  },
  build: { outDir: "dist", emptyOutDir: true },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
