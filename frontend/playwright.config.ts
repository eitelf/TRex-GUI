// End-to-end tests: real browser -> built UI -> bridge (trex-gui) -> TRex server.
// Needs a TRex server (E2E_TREX_HOST) and TREX_CLIENT_PATH for the bridge; see the wiki page Testing.
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 8766);
const PYTHON = process.env.E2E_PYTHON ?? "python";

export default defineConfig({
  testDir: "e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // own data dir: e2e never touches your real server database (#18)
    command: `"${PYTHON}" -m trex_gui --no-browser --host 127.0.0.1 --port ${PORT} --static-dir dist --data-dir e2e-data`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
