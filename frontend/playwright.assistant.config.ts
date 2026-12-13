import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
/** Isolated UI-only checks: no backend, database, models or real provider. */
export default defineConfig({
  testDir: "../tests/e2e", testMatch: "assistant-shell.spec.ts",
  workers: 1, retries: 0, timeout: 60000, expect: { timeout: 15000 },
  outputDir: "test-results/assistant", reporter: "list",
  use: { baseURL: "http://127.0.0.1:5176", viewport: { width: 1440, height: 1000 },
    screenshot: "only-on-failure", trace: "retain-on-failure",
    ...(process.env.DERMASOUL_TEST_CHROME ? { channel: "chrome" } : {}) },
  webServer: {
    command: "node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5176 --strictPort",
    cwd: root, url: "http://127.0.0.1:5176", reuseExistingServer: false,
    env: { VITE_ASSISTANT_ENABLED: "true" }, timeout: 30000,
  },
});
