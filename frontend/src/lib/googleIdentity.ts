export type GoogleIdentity = {
  initialize: (options: {
    client_id: string;
    nonce: string;
    callback: (response: { credential: string }) => void;
    auto_select: boolean;
  }) => void;
  renderButton: (element: HTMLElement, options: Record<string, string | number>) => void;
};

declare global {
  interface Window {
    google?: { accounts?: { id?: GoogleIdentity } };
  }
}

let libraryPromise: Promise<GoogleIdentity> | null = null;

function availableIdentity(): GoogleIdentity | undefined {
  const identity = window.google?.accounts?.id;
  return identity && typeof identity.initialize === "function" && typeof identity.renderButton === "function"
    ? identity : undefined;
}

function loadScriptAttempt(): Promise<GoogleIdentity> {
  const available = availableIdentity();
  if (available) return Promise.resolve(available);
  return new Promise<GoogleIdentity>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    let settled = false;
    const timeout = window.setTimeout(() => finish("timeout"), 30000);
    function finish(reason?: "timeout" | "network") {
      if (settled) return;
      settled = true;
      window.clearTimeout(timeout);
      script.onload = null;
      script.onerror = null;
      const identity = availableIdentity();
      if (identity) {
        resolve(identity);
      } else {
        script.remove();
        reject(new Error(reason === "timeout"
          ? "Google sign-in took too long to load. Check your connection and try again."
          : "Your browser could not reach Google sign-in. Check your connection or browser blocking settings, then try again."));
      }
    }
    script.onload = () => finish();
    script.onerror = () => finish("network");
    try {
      document.head.appendChild(script);
    } catch {
      finish("network");
    }
  });
}

export function loadGoogleIdentity(): Promise<GoogleIdentity> {
  const available = availableIdentity();
  if (available) return Promise.resolve(available);
  if (libraryPromise) return libraryPromise;
  // Share one request across mounts, retry once, then leave a manual retry available.
  libraryPromise = (async () => {
    try {
      return await loadScriptAttempt();
    } catch {
      await new Promise<void>((resolve) => window.setTimeout(resolve, 750));
      return await loadScriptAttempt();
    }
  })().catch((error: unknown) => {
    libraryPromise = null;
    throw error;
  });
  return libraryPromise;
}
