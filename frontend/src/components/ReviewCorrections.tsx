import { useCallback, useState, type FormEvent } from "react";
import toast from "react-hot-toast";
import type { ReviewDetail } from "../api/doctorReviews";
import { getCorrections, addCorrection } from "../api/reviewWorkflow";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { useUnsavedChanges } from "../contexts/DraftContext";

export function ReviewCorrections({ review }: { review: ReviewDetail }) {
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => getCorrections(review.id, offset), [review.id, offset]);
  const { data, loading, error: loadError, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState(""); const [correction, setCorrection] = useState(""); const [editing, setEditing] = useState(false); const [busy, setBusy] = useState(false);
  useUnsavedChanges(editing && Boolean(reason || correction));
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy) return; setBusy(true); setError(null);
    try { await addCorrection(review.id, reason.trim(), correction.trim()); setReason(""); setCorrection(""); setEditing(false); reload(); notifyCaseUpdated(); toast.success("Dated correction published. Original feedback was preserved."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <h2 className="text-xl font-semibold">Review corrections and history</h2>
    <p className="mt-2 text-sm text-forest-900/80">Dated corrections supplement the original published feedback above. Earlier text stays on record.</p>
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {loadError ? <StateBanner tone="error">{loadError}</StateBanner> : null}
    {refreshError ? <p className="mt-3 text-sm text-amber-900">{refreshError}</p> : null}
    {loading ? <p role="status" className="mt-3">Loading history…</p> : !page.items.length && !error && !loadError ? <p className="mt-3 text-sm">No corrections have been added.</p> : null}
    {!loading && !error && !loadError ? <ul className="mt-4 space-y-4">{page.items.map(row => <li key={row.id} className="rounded-xl border border-card-border p-4">
      <p className="text-sm font-semibold">{row.author_name} · {new Date(row.created_at).toLocaleString()}</p><p className="mt-2 whitespace-pre-wrap break-words text-sm"><strong>Reason:</strong> {row.reason}</p><p className="mt-3 whitespace-pre-wrap break-words">{row.correction}</p>
    </li>)}</ul> : null}
    {page.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous corrections</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next corrections</Button></div> : null}
    {!review.is_patient && review.status === "reviewed" && review.doctor_available ? <div className="mt-4"><Button variant="secondary" disabled={busy} onClick={() => setEditing(value => !value)}>{editing ? "Cancel correction" : "Add dated correction"}</Button></div> : null}
    {editing ? <form onSubmit={event => void submit(event)} className="mt-4 space-y-3">
      <label className="block text-sm font-medium">Reason for correction<textarea required minLength={5} maxLength={1000} disabled={busy} value={reason} onChange={event => setReason(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <label className="block text-sm font-medium">Correction<textarea required minLength={10} maxLength={6000} rows={5} disabled={busy} value={correction} onChange={event => setCorrection(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <Button type="submit" loading={busy}>Publish dated correction</Button>
    </form> : null}
  </GlassCard>;
}
