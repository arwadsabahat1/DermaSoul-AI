import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { securityHeaders } from "./securityHeaders.ts";

/**
 * Proxies /api → backend. Prefer `frontend/.env.development.local`:
 *   VITE_DEV_PROXY_TARGET=http://127.0.0.1:8010
 * Default 8010 avoids Windows WinError 10013 on port 8000 for some setups.
 */
const apiProxyTarget =
  process.env.VITE_DEV_PROXY_TARGET ?? "http://127.0.0.1:8010";

const apiProxy = {
  "/api": {
    target: apiProxyTarget,
    changeOrigin: true,
    // Local LLM can exceed default proxy timeouts; otherwise Vite returns 502 while Axios waits.
    timeout: 0,
    proxyTimeout: 0,
    // Avoid flaky keep-alive to uvicorn (intermittent ECONNRESET → browser sees 502 while logs show 200).
    configure: (proxy) => {
      proxy.on("proxyReq", (proxyReq) => {
        proxyReq.setHeader("Connection", "close");
      });
    },
  },
} as const;

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const headers = securityHeaders(env.VITE_API_URL);
  return {
    plugins: [
      react(),
      tailwindcss(),
      {
        name: "frontend-security-policy",
        transformIndexHtml: {
          order: "pre",
          handler() {
            // Framing directives require HTTP headers; the other protections also travel with the HTML.
            const policy = securityHeaders(
              env.VITE_API_URL,
              mode === "development",
            )["Content-Security-Policy"].replace(
              "; frame-ancestors 'none'",
              "",
            );
            return [
              {
                tag: "meta",
                attrs: {
                  "http-equiv": "Content-Security-Policy",
                  content: policy,
                },
                injectTo: "head-prepend",
              },
            ];
          },
        },
        generateBundle() {
          this.emitFile({
            type: "asset",
            fileName: "_headers",
            source:
              "/*\n" +
              Object.entries(headers)
                .map(([name, value]) => `  ${name}: ${value}`)
                .join("\n") +
              "\n",
          });
        },
      },
    ],
    server: {
      headers: securityHeaders(env.VITE_API_URL, true),
      port: 5173,
      proxy: { ...apiProxy },
    },
    preview: {
      headers,
      port: 4173,
      proxy: { ...apiProxy },
    },
  };
});
