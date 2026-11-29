import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import toast from "react-hot-toast";
import { fetchReview, fetchReviewImage, publishReview, withdrawReview, reviewStatusLabel } from "../api/doctorReviews";
import { ReviewWorkflowActions } from "../components/ReviewWorkflowActions";
import { CaseQuestions } from "../components/CaseQuestions";
import { CaseProgress } from "../components/CaseProgress";
import { ReviewCorrections } from "../components/ReviewCorrections";
import { CaseAppointments } from "../components/CaseAppointments";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { StateBanner } from "../components/ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { CaseTimeline } from "../components/CaseTimeline";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";
import { useUnsavedChanges } from "../contexts/DraftContext";

function ReviewPhoto({ reviewId }: { reviewId: string }) {
  const [source, setSource] = useState<string | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let cancelled = false;
    let url: string | null = null;
    fetchReviewImage(reviewId).then(value => {
      if (cancelled) URL.revokeObjectURL(value); else { url = value; setSource(value); }
    }).catch(() => { if (!cancelled) setError(true); });
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [reviewId]);
  return source ? <img src={source} alt="Patient-shared assessment" className="max-h-96 w-full rounded-2xl object-contain" /> : <p className="text-sm">{error ? "The shared image is unavailable." : "Loading shared image…"}</p>;
}

export function DoctorReviewDetailPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const load = useCallback(() => fetchReview(id ?? ""), [id]);
  const { data: review, loading, error: loadError, refreshError, reload } = useLiveResource(load);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [assessment, setAssessment] = useState("");
  const [advice, setAdvice] = useState("");
  const [followUp, setFollowUp] = useState("");
  useUnsavedChanges(Boolean(assessment || advice || followUp));
  useEffect(() => { setAssessment(""); setAdvice(""); setFollowUp(""); setError(null); }, [id]);
  useEffect(() => {
    if (!review || !location.hash) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(location.hash.slice(1));
      if (!target) return;
      // Match native anchor navigation for keyboard and screen-reader users.
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "start" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [review?.id, location.hash, location.search]);
  async function submit(event: FormEvent) {
    event.preventDefault(); if (!id || busy) return;
    setBusy(true); setError(null);
    try {
      await publishReview(id, { assessment: assessment.trim(), advice: advice.trim(), follow_up: followUp.trim() });
      setAssessment(""); setAdvice(""); setFollowUp("");
      toast.success("Review published. The patient has an in-app notification.");
      reload(); notifyCaseUpdated();
    } catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function withdraw() {
    if (!id || busy || !window.confirm("Stop the dermatologist’s access to this case and its images, and cancel outstanding appointments for it? Feedback already submitted stays visible to you.")) return;
    setBusy(true); setError(null);
    try { await withdrawReview(id); reload(); notifyCaseUpdated(); toast.success("Sharing stopped."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  const c = review?.consultation;
  return <div className="mx-auto max-w-4xl space-y-5 pb-10">
    <Link to={review && !review.is_patient ? "/app/reviews?inbox=1" : "/app/reviews"} className="text-sm font-semibold text-teal-deep underline">Back to reviews</Link>
    {error || loadError ? <StateBanner tone="error">{error || loadError}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    {loading ? <p role="status">Loading review request…</p> : null}
    {!loading && !review ? <Button variant="secondary" onClick={reload}>Try again</Button> : null}
    {review && c ? <>
      <GlassCard className="ds-case-header"><h1 className="text-2xl font-semibold">{review.is_patient ? `Review by ${review.doctor_name}` : `Assessment shared by ${review.patient_name}`}</h1>
        <p className="mt-2 text-sm">{review.status === "withdrawn" ? "Sharing stopped — the dermatologist can no longer open this case" : reviewStatusLabel(review.status)}</p>
        {review.decline_reason ? <p className="mt-3 whitespace-pre-wrap break-words text-sm"><strong>Reason for declining:</strong> {review.decline_reason}</p> : null}
        {!review.doctor_available && review.status !== "withdrawn" ? <p className="mt-3 text-sm">This doctor’s access is currently unavailable. Your saved records remain visible here.</p> : null}
        <p className="mt-2 text-xs text-forest-900/80">Shared {new Date(review.consented_at).toLocaleString()}</p>
        {review.patient_message ? <div className="mt-4"><h2 className="font-semibold">Patient’s question</h2><p className="mt-1 whitespace-pre-wrap break-words text-sm">{review.patient_message}</p></div> : null}
        {review.is_patient && review.status !== "withdrawn" ? <div className="mt-4"><Button variant="secondary" loading={busy} onClick={() => void withdraw()}>Stop sharing with this doctor</Button></div> : null}
      </GlassCard>
      <nav aria-label="Case sections" className="ds-case-sections flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold text-teal-deep underline">
        {[...(review.assessment ? [["feedback", "Doctor feedback"]] : []), ["timeline", "Case timeline"], ["questions", "Questions"], ["progress", "Progress"], ["case-appointments", "Appointments"]].map(([anchor, label]) => <Link key={anchor} to={{ pathname: location.pathname, search: location.search, hash: `#${anchor}` }} className="inline-flex min-h-10 items-center">{label}</Link>)}
      </nav>
      <ReviewWorkflowActions review={review} onChanged={() => { reload(); notifyCaseUpdated(); }} />
      {(c.risk_level.toLowerCase() === "high" || c.urgency_class?.toLowerCase() === "high" || c.red_flags?.length) ? <StateBanner tone="error">This assessment contains urgent warning indicators. Follow the original urgent guidance; do not wait for an online review in an emergency.</StateBanner> : null}
      {review.assessment ? <section id="feedback" className="scroll-mt-20"><GlassCard className="border-teal/30 bg-teal/5">
        <h2 className="text-xl font-semibold">Dermatologist’s review</h2><p className="mt-1 text-sm">{review.doctor_name} · {review.reviewed_at ? new Date(review.reviewed_at).toLocaleString() : ""}</p>
        <div className="mt-5 space-y-4">{[["Assessment", review.assessment], ["Advice", review.advice], ["Follow-up", review.follow_up]].map(([label, value]) => <div key={label}><h3 className="font-semibold">{label}</h3><p className="mt-1 whitespace-pre-wrap break-words text-sm">{value}</p></div>)}</div>
      </GlassCard></section> : null}
      <CaseTimeline review={review} />
      <section id="original-assessment" className="scroll-mt-20"><GlassCard><h2 className="text-xl font-semibold">Original AI assessment</h2><p className="mt-1 text-sm text-forest-900/80">Saved {new Date(c.created_at).toLocaleString()}. These automated results are separate from the dermatologist’s review.</p>
        {review.has_image ? <div className="mt-5"><ReviewPhoto reviewId={review.id} /></div> : null}
        <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
          {[["AI suggested condition", `${c.predicted_disease} (${(c.disease_confidence * 100).toFixed(1)}%)`], ["AI skin type", c.predicted_skin_type], ["Risk indicator", c.risk_level], ["Symptoms", c.symptoms], ["Duration", c.duration], ["Severity", c.severity], ["Recorded medical history", c.medical_history]].map(([label, value]) => <div key={label}><dt className="font-semibold">{label}</dt><dd className="mt-1 whitespace-pre-wrap break-words text-forest-900/80">{value || "Not recorded"}</dd></div>)}
        </dl>
        {c.red_flags?.length ? <p className="mt-4 text-sm"><strong>Warning indicators:</strong> {c.red_flags.join(", ")}</p> : null}
        <p className="mt-4 whitespace-pre-wrap text-sm">{c.doctor_warning}</p>{c.assessment_summary ? <p className="mt-3 whitespace-pre-wrap text-sm">{c.assessment_summary}</p> : null}
        <p className="mt-3 text-xs text-forest-900/80">{c.ai_limitations || "AI results are support information and do not establish a diagnosis."}</p>
        {review.is_patient ? <Link className="mt-4 inline-block text-sm font-semibold text-teal-deep underline" to={`/app/consultations/${c.id}`}>Open full original assessment</Link> : null}
      </GlassCard></section>
      {!review.is_patient && review.status === "in_review" ? <GlassCard><h2 className="text-xl font-semibold">Write your review</h2><p className="mt-2 text-sm text-forest-900/80">Your response will be visible to the patient and recorded with your name and submission time. Later corrections are added with a date while preserving this original feedback.</p>
        <form onSubmit={event => void submit(event)} className="mt-5 space-y-4">
          <label className="block text-sm font-medium">Your assessment<textarea required minLength={10} maxLength={6000} rows={5} value={assessment} disabled={busy} onChange={event => setAssessment(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
          <label className="block text-sm font-medium">Advice<textarea required minLength={10} maxLength={6000} rows={5} value={advice} disabled={busy} onChange={event => setAdvice(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
          <label className="block text-sm font-medium">Follow-up instructions<textarea required minLength={3} maxLength={2000} rows={3} value={followUp} disabled={busy} onChange={event => setFollowUp(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
          <Button type="submit" loading={busy}>Publish review to patient</Button>
        </form>
      </GlassCard> : null}
      {review.reviewed_at ? <section id="corrections" className="scroll-mt-20"><ReviewCorrections review={review} /></section> : null}
      <section id="questions" className="scroll-mt-20"><CaseQuestions review={review} /></section>
      <section id="progress" className="scroll-mt-20"><CaseProgress review={review} /></section>
      <section id="case-appointments" className="scroll-mt-20"><CaseAppointments review={review} /></section>
    </> : null}
  </div>;
}
