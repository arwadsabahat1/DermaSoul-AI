import axios, { type InternalAxiosRequestConfig } from "axios";

// Remove credentials left by older releases; they are never exchanged or accepted.
try {
  localStorage.removeItem("dermasoul_token");
} catch {
  /* storage may be unavailable */
}

// Development uses Vite's /api proxy so localhost cookies stay on the frontend origin.
export const apiBaseUrl = import.meta.env.PROD
  ? (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "")
  : "";
export const AUTH_REQUEST_TIMEOUT_MS = 90_000;
const options = {
  baseURL: `${apiBaseUrl}/api`,
  withCredentials: true,
  headers: { Accept: "application/json" },
};
export const api = axios.create({ ...options, timeout: 18_000 });
const csrfClient = axios.create({
  ...options,
  timeout: AUTH_REQUEST_TIMEOUT_MS,
});
let csrfToken: string | null = null;
let csrfRequest: Promise<string> | null = null;
let sessionEpoch = 0;
let csrfRevision = 0;
type SessionRequest = InternalAxiosRequestConfig & {
  sessionEpoch?: number;
  csrfRetried?: boolean;
};

export function resetCsrfToken() {
  csrfToken = null;
  csrfRequest = null;
  ++csrfRevision;
}
/** Responses and retries from a previous account must never affect the current account. */
export function advanceSessionEpoch() {
  ++sessionEpoch;
  resetCsrfToken();
}

async function getCsrfToken(): Promise<string> {
  if (csrfToken) return csrfToken;
  if (!csrfRequest) {
    const revision = csrfRevision;
    const request = csrfClient
      .get<{ csrf_token: string }>("/auth/csrf")
      .then(({ data }) => {
        if (revision === csrfRevision) csrfToken = data.csrf_token;
        return data.csrf_token;
      })
      .finally(() => {
        if (csrfRequest === request) csrfRequest = null;
      });
    csrfRequest = request;
  }
  return csrfRequest;
}

api.interceptors.request.use(async (config) => {
  const request = config as SessionRequest;
  request.sessionEpoch ??= sessionEpoch;
  if (request.sessionEpoch !== sessionEpoch)
    throw new axios.CanceledError("Session changed");
  if (
    !["get", "head", "options"].includes((config.method ?? "get").toLowerCase())
  ) {
    config.headers.set("X-CSRF-Token", await getCsrfToken());
  }
  if (request.sessionEpoch !== sessionEpoch)
    throw new axios.CanceledError("Session changed");
  return config;
});

api.interceptors.response.use(
  (response) => {
    if ((response.config as SessionRequest).sessionEpoch !== sessionEpoch)
      throw new axios.CanceledError("Session changed");
    if (typeof response.data?.csrf_token === "string")
      csrfToken = response.data.csrf_token;
    return response;
  },
  async (error: unknown) => {
    if (axios.isAxiosError(error)) {
      const config = error.config as SessionRequest | undefined;
      if (config && config.sessionEpoch !== sessionEpoch)
        return Promise.reject(new axios.CanceledError("Session changed"));
      if (
        error.response?.status === 403 &&
        error.response.data?.detail?.code === "csrf_failed" &&
        config &&
        !config.csrfRetried
      ) {
        // This specific rejection happens before any application mutation, making one retry safe.
        config.csrfRetried = true;
        resetCsrfToken();
        await getCsrfToken();
        return api.request(config);
      }
      if (
        error.response?.status === 401 &&
        config &&
        !config.url?.startsWith("/auth/")
      ) {
        // AuthProvider owns /auth/me and checks its attempt before changing user state.
        // An ordinary anonymous startup must not invalidate public page requests.
        window.dispatchEvent(new Event("dermasoul:session-ended"));
      }
    }
    return Promise.reject(error);
  },
);
