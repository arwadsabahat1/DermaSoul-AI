import { useState } from "react";
import toast from "react-hot-toast";
import type { ReviewDetail } from "../api/doctorReviews";
import { setReviewStatus } from "../api/reviewWorkflow";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";

export function ReviewWorkflowActions({ review, onChanged }: { review: ReviewDetail; onChanged: () => void }) {
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (review.is_patient || !["pending", "accepted", "in_review"].includes(review.status)) return null;
  async function change(status: "accepted" | "in_review" | "declined") {
    if (busy) return;
    setBusy(true); setError(null);
    try { await setReviewStatus(review.id, status, reason.trim()); toast.success("Request status updated."); onChanged(); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <h2 className="text-lg font-semibold">Manage this request</h2>
    <p className="mt-2 text-sm text-forest-900/80">Accept the case, then start your review. The patient receives status updates.</p>
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    <div className="mt-4 flex flex-wrap gap-3">
      {review.status === "pending" ? <Button loading={busy} onClick={() => void change("accepted")}>Accept request</Button> : null}
      {review.status === "accepted" ? <Button loading={busy} onClick={() => void change("in_review")}>Start review</Button> : null}
      <Button variant="secondary" disabled={busy} onClick={() => setDeclining(value => !value)}>{declining ? "Keep this request" : "Decline request"}</Button>
    </div>
    {declining ? <form className="mt-4 space-y-3" onSubmit={event => { event.preventDefault(); void change("declined"); }}>
      <label className="block text-sm font-medium">Reason for declining<textarea required minLength={5} maxLength={2000} value={reason} disabled={busy} onChange={event => setReason(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <p className="text-sm text-forest-900/80">The patient will see this reason. Any outstanding appointments for this case will be cancelled.</p>
      <Button type="submit" variant="danger" loading={busy}>Confirm decline</Button>
    </form> : null}
  </GlassCard>;
}
