import { useEffect, useState } from "react";
import toast from "react-hot-toast";
import { getActivity, getDelivery, retryDelivery, type ActivityItem, type DeliveryItem } from "../api/reviewWorkflow";
import type { Page } from "../api/doctorReviews";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { StateBanner } from "../components/ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";

export function AdminReviewActivityPage() {
  const [tab, setTab] = useState<"activity" | "delivery">("activity"); const [offset, setOffset] = useState(0); const [action, setAction] = useState("");
  const [activity, setActivity] = useState<Page<ActivityItem>>({ items: [], total: 0 }); const [delivery, setDelivery] = useState<Page<DeliveryItem> & { counts: Record<string, number> }>({ items: [], total: 0, counts: {} });
  const [attempt, setAttempt] = useState(0); const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false; setLoading(true); setError(null);
    const load = async () => {
      if (tab === "activity") { const data = await getActivity(offset, action); if (!cancelled) setActivity(data); }
      else { const data = await getDelivery(offset); if (!cancelled) setDelivery(data); }
    };
    load().catch(e => { if (!cancelled) setError(getApiErrorMessage(e)); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [tab, offset, action, attempt]);
  async function retry(id: string) {
    if (busy) return; setBusy(true); setError(null);
    try { await retryDelivery(id); setAttempt(value => value + 1); toast.success("Email retry queued."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  const total = tab === "activity" ? activity.total : delivery.total;
  const deliveryLabel = (value: string) => ({ sent: "Accepted by mail server", failed: "Retry scheduled", pending: "Queued", exhausted: "Needs attention", disabled: "Email disabled", cancelled: "Delivery cancelled" })[value] ?? value;
  return <div className="space-y-5">
    <GlassCard><h2 className="text-xl font-semibold">Review activity and email delivery</h2><p className="mt-2 text-sm text-forest-900/80">Activity records identify actions and their time. Clinical text, photos, passwords and credential references are excluded.</p>
      <div className="mt-4 flex flex-wrap gap-3"><Button variant={tab === "activity" ? "primary" : "secondary"} onClick={() => { setOffset(0); setTab("activity"); }}>Activity history</Button><Button variant={tab === "delivery" ? "primary" : "secondary"} onClick={() => { setOffset(0); setTab("delivery"); }}>Email delivery</Button><Button variant="secondary" onClick={() => setAttempt(value => value + 1)}>Refresh activity</Button></div>
      {tab === "activity" ? <label className="mt-4 block text-sm font-medium">Filter activity<select value={action} onChange={event => { setOffset(0); setAction(event.target.value); }} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3"><option value="">All actions</option>{["doctor.approved", "doctor.revoked", "case.shared", "case.viewed", "case.image_viewed", "case.accepted", "case.in_review", "case.declined", "case.withdrawn", "question.asked", "question.answered", "review.published", "review.corrected", "progress.shared", "progress.image_viewed", "appointment.requested", "appointment.confirmed", "appointment.cancelled", "notification.delivery_failed", "notification.retry_requested"].map(value => <option key={value} value={value}>{value.replaceAll(".", " · ").replaceAll("_", " ")}</option>)}</select></label> : <p className="mt-4 text-sm">Failed emails retry automatically. “Accepted by mail server” confirms SMTP acceptance; it does not confirm that the recipient read the email.</p>}
    </GlassCard>
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {loading ? <p role="status">Loading records…</p> : !error && tab === "activity" ? <GlassCard>{!activity.items.length ? <p>No activity matches this filter.</p> : <ul className="space-y-3">{activity.items.map(row => <li key={row.id} className="rounded-xl border border-card-border p-4"><p className="font-semibold capitalize">{row.action.replaceAll(".", " · ").replaceAll("_", " ")}</p><p className="mt-1 break-all text-sm">{row.actor_email || (row.actor_role === "system" ? "System" : "Deleted account")} · {row.actor_role}</p><p className="mt-2 text-xs text-forest-900/80">{new Date(row.created_at).toLocaleString()} · {row.resource_type}{row.resource_id ? ` ${row.resource_id.slice(0, 8)}` : ""}</p></li>)}</ul>}</GlassCard> : !error && tab === "delivery" ? <GlassCard>
      <div className="mb-4 flex flex-wrap gap-2">{Object.entries(delivery.counts).map(([status, count]) => <span key={status} className="rounded-full bg-teal/10 px-3 py-1 text-sm">{deliveryLabel(status)}: {count}</span>)}</div>
      {!delivery.items.length ? <p>No review notifications yet.</p> : <ul className="space-y-3">{delivery.items.map(row => <li key={row.id} className="rounded-xl border border-card-border p-4"><div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0"><p className="font-medium">{row.message}</p><p className="mt-1 text-sm">{deliveryLabel(row.email_status)} · {row.attempt_count} {row.attempt_count === 1 ? "attempt" : "attempts"}</p>{row.next_attempt_at ? <p className="mt-1 text-xs text-forest-900/80">Next check: {new Date(row.next_attempt_at).toLocaleString()}</p> : null}</div>{["failed", "disabled", "exhausted"].includes(row.email_status) ? <Button variant="secondary" disabled={busy} onClick={() => void retry(row.id)}>Retry email</Button> : null}</div></li>)}</ul>}
    </GlassCard> : null}
    {!error && total > 30 ? <div className="flex flex-wrap items-center gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 30))}>Previous records</Button><span className="text-sm">{offset + 1}–{Math.min(offset + 30, total)} of {total}</span><Button variant="secondary" disabled={offset + 30 >= total || loading} onClick={() => setOffset(value => value + 30)}>Next records</Button></div> : null}
  </div>;
}
