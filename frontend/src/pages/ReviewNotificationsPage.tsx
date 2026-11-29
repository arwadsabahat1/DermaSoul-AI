import { useCallback, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { readReviewNotification, reviewNotifications, type ReviewNotification } from "../api/doctorReviews";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { PageHeader } from "../components/ui/PageHeader";
import { StateBanner } from "../components/ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";

export function ReviewNotificationsPage() {
  const [offset, setOffset] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setError] = useState<string | null>(null);
  const load = useCallback(() => reviewNotifications(offset), [offset]);
  const { data, loading, error: loadError, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const error = actionError ?? loadError;
  const navigate = useNavigate();
  async function open(row: ReviewNotification) {
    if (busyId) return;
    setBusyId(row.id);
    try { await readReviewNotification(row.id); notifyCaseUpdated(); navigate(row.target_path || `/app/reviews/${row.review_id}`); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusyId(null); }
  }
  return <div className="space-y-5 pb-10">
    <PageHeader eyebrow="Your updates" title="Review notifications" description="Requests and dermatologist feedback are recorded here, even if an email cannot be delivered." />
    <div className="flex flex-wrap gap-4"><Link to="/app/reviews" className="text-sm font-semibold text-teal-deep underline">My reviews</Link><Button variant="secondary" onClick={() => { setError(null); reload(); }}>Refresh</Button></div>
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    {loading ? <p role="status">Loading notifications…</p> : !error && !page.items.length ? <GlassCard>No review notifications yet.</GlassCard> : null}
    {!loading && !error ? page.items.map(row => <GlassCard key={row.id} className={`ds-notification ${row.read_at ? "ds-notification--read" : "ds-notification--new"}`}>
      <div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0">
        <p className={row.read_at ? "text-forest-900/80" : "font-semibold"}>{row.message}{!row.read_at ? " · New" : ""}</p>
        <p className="mt-2 text-xs text-forest-900/80">{new Date(row.created_at).toLocaleString()}</p>
        {row.email_status === "failed" ? <p className="mt-1 text-xs text-forest-900/80">Email delivery will be retried; this in-app update is saved.</p> : ["disabled", "exhausted"].includes(row.email_status) ? <p className="mt-1 text-xs text-forest-900/80">Email unavailable; this in-app update is saved.</p> : null}
      </div><Button variant="secondary" disabled={Boolean(busyId)} loading={busyId === row.id} onClick={() => void open(row)}>Open update</Button></div>
    </GlassCard>) : null}
    {!error && page.total > 20 ? <div className="flex gap-3"><Button variant="secondary" disabled={loading || offset === 0} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous</Button><Button variant="secondary" disabled={loading || offset + 20 >= page.total} onClick={() => setOffset(value => value + 20)}>Next</Button></div> : null}
  </div>;
}
