/** Shared by local servers and the generated static-host _headers artifact. */
export function securityHeaders(apiUrl = "", development = false) {
  const apiOrigin =
    apiUrl && !apiUrl.startsWith("/") ? new URL(apiUrl).origin : "";
  const csp = [
    "default-src 'self'",
    `script-src 'self' https://accounts.google.com/gsi/client${development ? " 'unsafe-inline'" : ""}`,
    "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style",
    "font-src 'self'",
    "img-src 'self' blob: data: https:",
    `connect-src 'self' https://accounts.google.com/gsi/ https://accounts.google.com/o/fedcm/ ${apiOrigin}${development ? " ws: wss:" : ""}`.trim(),
    "frame-src 'self' https://accounts.google.com/gsi/ https://accounts.google.com/o/fedcm/ https://www.google.com/maps https://www.google.com/maps/",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  return {
    "Content-Security-Policy": csp,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
    "Permissions-Policy":
      "camera=(self), microphone=(), geolocation=(), payment=()",
    ...(development ? {} : { "Strict-Transport-Security": "max-age=31536000" }),
  };
}
