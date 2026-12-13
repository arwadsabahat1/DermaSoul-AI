import { defineConfig, devices } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const python =
  process.env.DERMASOUL_TEST_PYTHON ??
  (process.platform === "win32"
    ? path.join(root, "../backend/venv/Scripts/python.exe")
    : "python");
export default defineConfig({
  testDir: "../tests/e2e",
  // The optional assistant has its own UI-only config and explicit flag.
  testIgnore: "assistant-shell.spec.ts",
  workers: 1,
  fullyParallel: false,
  timeout: 90_000,
  expect: { timeout: 30_000 },
  retries: 0,
  outputDir: "test-results",
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:5175",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    ...(process.env.DERMASOUL_TEST_SOFTWARE_RENDERING
      ? { launchOptions: { args: ["--use-angle=swiftshader"] } }
      : {}),
    ...(process.env.DERMASOUL_TEST_CHROME ? { channel: "chrome" } : {}),
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `"${python}" -B "${path.join(root, "../tests/integration/browser_server.py")}"`,
      cwd: path.join(root, "../backend"),
      url: "http://127.0.0.1:8011/test/health",
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npm run ${process.env.DERMASOUL_TEST_PREVIEW ? "preview" : "dev"} -- --host 127.0.0.1 --port 5175 --strictPort`,
      cwd: root,
      url: "http://127.0.0.1:5175",
      reuseExistingServer: false,
      timeout: 60_000,
      env: { VITE_DEV_PROXY_TARGET: "http://127.0.0.1:8011" },
    },
  ],
});
