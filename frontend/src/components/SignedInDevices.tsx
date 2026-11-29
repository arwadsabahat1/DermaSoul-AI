import { useCallback, useState } from "react";
import toast from "react-hot-toast";
import { api } from "../api/client";
import { useLiveResource } from "../hooks/useLiveResource";
import { getApiErrorMessage } from "../lib/errors";
import { GlassCard } from "./ui/GlassCard";
import { Button } from "./ui/Button";
import { StateBanner } from "./ui/StateBanner";

interface Session { id: string; device_name: string; current: boolean; created_at: string; last_seen_at: string; expires_at: string }
export function SignedInDevices() {
  const load = useCallback(async () => (await api.get<Session[]>("/auth/sessions")).data, []);
  const { data, loading, error, refreshError, reload } = useLiveResource(load);
  const [busy, setBusy] = useState(false);
  async function revoke(id?: string) {
    if (busy) return; setBusy(true);
    try {
      if (id) await api.delete(`/auth/sessions/${id}`);
      else await api.post("/auth/sessions/revoke-others");
      toast.success(id ? "Session signed out." : "Other sessions signed out."); reload();
    } catch (failure) { toast.error(getApiErrorMessage(failure)); }
    finally { setBusy(false); }
  }
  return <GlassCard>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">Signed-in devices</h2><Button variant="ghost" disabled={loading || busy} onClick={reload}>Refresh devices</Button></div>
    <p className="mt-2 text-sm text-forest-900/80">Review your active sessions and sign out devices you no longer use. Device names are approximate.</p>
    {loading ? <p role="status" className="mt-3">Loading sessions…</p> : null}
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    {data ? <ul className="mt-4 divide-y divide-card-border">{data.map(session => <li key={session.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
      <div className="min-w-0"><p className="break-words font-semibold">{session.device_name}{session.current ? " · This session" : ""}</p><p className="mt-1 text-xs text-forest-900/80">Last active {new Date(session.last_seen_at).toLocaleString()}</p><p className="mt-1 text-xs text-forest-900/80">Expires {new Date(session.expires_at).toLocaleString()}</p></div>
      {!session.current ? <Button variant="secondary" disabled={busy} onClick={() => void revoke(session.id)}>Sign out device</Button> : null}
    </li>)}</ul> : null}
    {data && data.filter(session => !session.current).length > 0 ? <Button variant="secondary" disabled={busy} onClick={() => void revoke()}>Sign out all other devices</Button> : null}
  </GlassCard>;
}
