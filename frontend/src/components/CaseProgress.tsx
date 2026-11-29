import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import toast from "react-hot-toast";
import { fetchReviewImage, type ReviewDetail } from "../api/doctorReviews";
import { getProgress, progressPhoto, shareProgress, type ProgressUpdate } from "../api/reviewWorkflow";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";
import { useUnsavedChanges } from "../contexts/DraftContext";

function ProtectedPhoto({ reviewId, progressId }: { reviewId: string; progressId?: string }) {
  const [source, setSource] = useState<string | null>(null); const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false; let url: string | null = null;
    const request = progressId ? progressPhoto(reviewId, progressId) : fetchReviewImage(reviewId);
    request.then(value => { if (cancelled) URL.revokeObjectURL(value); else { url = value; setSource(value); } }).catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [reviewId, progressId]);
  return source ? <img src={source} alt={progressId ? "Shared follow-up photo" : "Original shared photo"} className="h-64 w-full rounded-xl bg-page object-contain" /> : <p className="p-4 text-sm">{failed ? "Image unavailable or access has ended." : "Loading photo…"}</p>;
}

function ProgressItem({ review, row }: { review: ReviewDetail; row: ProgressUpdate }) {
  const [compare, setCompare] = useState(false);
  return <li className="rounded-xl border border-card-border p-4">
    <p className="text-xs text-forest-900/80">Patient update · {new Date(row.created_at).toLocaleString()}</p><p className="mt-2 whitespace-pre-wrap break-words text-sm">{row.symptoms}</p>
    {row.has_photo ? <div className="mt-3"><Button variant="secondary" onClick={() => setCompare(value => !value)}>{compare ? "Close photo comparison" : "Compare photos"}</Button></div> : null}
    {compare ? <div className="mt-4 grid gap-4 md:grid-cols-2">
      <figure><figcaption className="mb-2 text-sm font-medium">Original assessment photo</figcaption>{review.has_image ? <ProtectedPhoto reviewId={review.id} /> : <p className="text-sm">No original photo stored.</p>}</figure>
      <figure><figcaption className="mb-2 text-sm font-medium">Follow-up · {new Date(row.created_at).toLocaleDateString()}</figcaption><ProtectedPhoto reviewId={review.id} progressId={row.id} /></figure>
    </div> : null}
  </li>;
}

export function CaseProgress({ review }: { review: ReviewDetail }) {
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => getProgress(review.id, offset), [review.id, offset]);
  const { data, loading, error: loadError, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const [error, setError] = useState<string | null>(null);
  const [symptoms, setSymptoms] = useState(""); const [file, setFile] = useState<File | null>(null); const [consent, setConsent] = useState(false); const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const allowed = review.doctor_available && ["accepted", "in_review", "reviewed"].includes(review.status);
  useUnsavedChanges(review.is_patient && allowed && Boolean(symptoms || file));
  async function submit(event: FormEvent) {
    event.preventDefault(); if (!consent || busy) return; setBusy(true); setError(null);
    try {
      await shareProgress(review.id, symptoms.trim(), file); setSymptoms(""); setFile(null); setConsent(false); if (fileInput.current) fileInput.current.value = "";
      setOffset(0); reload(); notifyCaseUpdated(); toast.success("Follow-up update shared with your doctor.");
    } catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">Follow-up progress</h2><Button variant="secondary" disabled={loading} onClick={reload}>Refresh progress</Button></div>
    <p className="mt-2 text-sm text-forest-900/80">Updates stay with this case. Photo comparisons help the doctor review changes; the app does not determine improvement from these photos.</p>
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {loadError ? <StateBanner tone="error">{loadError}</StateBanner> : null}
    {refreshError ? <p className="mt-3 text-sm text-amber-900">{refreshError}</p> : null}
    {loading ? <p className="mt-3" role="status">Loading progress…</p> : !error && !loadError && !page.items.length ? <p className="mt-3 text-sm">No follow-up updates yet.</p> : null}
    {!loading && !error && !loadError ? <ul className="mt-4 space-y-3">{page.items.map(row => <ProgressItem key={row.id} review={review} row={row} />)}</ul> : null}
    {page.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous updates</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next updates</Button></div> : null}
    {review.is_patient && allowed ? <form onSubmit={event => void submit(event)} className="mt-5 space-y-3">
      <label className="block text-sm font-medium">Symptom update<textarea required minLength={3} maxLength={2000} rows={4} value={symptoms} disabled={busy} onChange={event => setSymptoms(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <label className="block text-sm font-medium">Follow-up photo (optional)<input ref={fileInput} type="file" accept="image/png,image/jpeg" disabled={busy} onChange={event => setFile(event.target.files?.[0] ?? null)} className="mt-2 block w-full text-sm" /></label>
      <label className="flex items-start gap-3 text-sm"><input type="checkbox" required checked={consent} disabled={busy} onChange={event => setConsent(event.target.checked)} className="mt-1" /><span>I agree to share this symptom update and optional photo with {review.doctor_name} as part of this case.</span></label>
      <Button type="submit" loading={busy} disabled={!consent}>Share follow-up update</Button>
    </form> : null}
  </GlassCard>;
}
