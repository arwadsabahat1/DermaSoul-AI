import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "../tests/e2e", testMatch: "clinics.spec.ts", workers: 1,
  timeout: 45_000, expect: { timeout: 12_000 }, retries: 0,
  outputDir: "test-results/clinics", reporter: "list",
  use: { baseURL: "http://127.0.0.1:5177", viewport: { width: 1440, height: 1000 }, screenshot: "only-on-failure", trace: "retain-on-failure", channel: "chrome", launchOptions: { args: ["--disable-gpu"] } },
  webServer: { command: "node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5177 --strictPort", url: "http://127.0.0.1:5177", reuseExistingServer: false, timeout: 30000 },
});
