import { useCallback, useEffect, useRef, useState } from "react";
import { getApiErrorMessage } from "../lib/errors";

/** Refresh saved data without resetting forms or replacing the page with a loading screen. */
export function useLiveResource<T>(load: () => Promise<T>) {
  const [source, setSource] = useState(() => load);
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const request = useRef<() => void>(() => {});
  const reload = useCallback(() => request.current(), []);
  useEffect(() => {
    setSource(() => load);
    let active = true;
    let inFlight = false;
    let queued = false;
    let hasData = false;
    setData(null);
    setLoading(true);
    setError(null);
    setRefreshError(null);
    setUpdatedAt(null);
    async function refresh() {
      if (inFlight || !active) return;
      inFlight = true;
      try {
        const value = await load();
        if (active) {
          hasData = true;
          setData(value);
          setError(null);
          setRefreshError(null);
          setUpdatedAt(new Date());
        }
      } catch (failure) {
        if (active) {
          const status = (failure as { response?: { status?: number } })
            ?.response?.status;
          if (status && [401, 403, 404].includes(status)) {
            hasData = false;
            setData(null);
            setError(getApiErrorMessage(failure));
            setRefreshError(null);
          } else if (hasData)
            setRefreshError(
              "Updates are temporarily unavailable. Showing the last loaded information.",
            );
          else setError(getApiErrorMessage(failure));
        }
      } finally {
        inFlight = false;
        if (active) setLoading(false);
        if (active && queued) {
          queued = false;
          void refresh();
        }
      }
    }
    function quietRefresh() {
      if (document.visibilityState === "hidden") return;
      if (
        document.activeElement?.matches(
          "input, textarea, select, [contenteditable='true']",
        )
      )
        return;
      void refresh();
    }
    request.current = () => {
      if (inFlight) queued = true;
      else void refresh();
    };
    void refresh();
    const timer = window.setInterval(quietRefresh, 30_000);
    window.addEventListener("focus", quietRefresh);
    document.addEventListener("visibilitychange", quietRefresh);
    window.addEventListener("dermasoul:case-updated", quietRefresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", quietRefresh);
      document.removeEventListener("visibilitychange", quietRefresh);
      window.removeEventListener("dermasoul:case-updated", quietRefresh);
    };
  }, [load]);
  const current = source === load;
  return {
    data: current ? data : null,
    loading: !current || loading,
    error: current ? error : null,
    refreshError: current ? refreshError : null,
    updatedAt: current ? updatedAt : null,
    reload,
  };
}

export function notifyCaseUpdated() {
  window.dispatchEvent(new Event("dermasoul:case-updated"));
}
