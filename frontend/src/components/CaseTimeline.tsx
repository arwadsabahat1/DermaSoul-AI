import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { CalendarDays, Check, ClipboardList, MessageCircle, Share2, Stethoscope } from "lucide-react";
import type { ReviewDetail } from "../api/doctorReviews";
import { caseWaitingLabel, fetchCaseTimeline } from "../api/patientDashboard";
import { useLiveResource } from "../hooks/useLiveResource";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";

const events: Record<string, { patient: string; doctor?: string; section?: string; action?: string }> = {
  assessment: { patient: "Original assessment saved", section: "original-assessment", action: "View assessment" },
  shared: { patient: "You shared your assessment", doctor: "The patient shared an assessment" },
  accepted: { patient: "The doctor accepted your request" },
  started: { patient: "The doctor started reviewing your case" },
  declined: { patient: "The doctor declined the request" },
  feedback: { patient: "The doctor published feedback", section: "feedback", action: "Read feedback" },
  withdrawn: { patient: "You stopped sharing this case", doctor: "The patient stopped sharing this case" },
  question: { patient: "The doctor asked a question", section: "questions", action: "View questions" },
  answer: { patient: "You submitted an answer", doctor: "The patient submitted an answer", section: "questions", action: "View answers" },
  correction: { patient: "The doctor added a dated correction", section: "corrections", action: "Read correction" },
  progress: { patient: "You shared a progress update", doctor: "The patient shared a progress update", section: "progress", action: "View progress" },
  appointment_requested: { patient: "You requested an appointment", doctor: "The patient requested an appointment", section: "case-appointments", action: "View appointments" },
  appointment_confirmed: { patient: "The appointment was confirmed", section: "case-appointments", action: "View appointments" },
  appointment_declined: { patient: "The appointment request was declined", section: "case-appointments", action: "View appointments" },
  appointment_cancelled: { patient: "The appointment was cancelled", section: "case-appointments", action: "View appointments" },
  appointment_completed: { patient: "The appointment was marked completed", section: "case-appointments", action: "View appointments" },
  appointment_expired: { patient: "The unconfirmed appointment request was closed as expired", section: "case-appointments", action: "View appointments" },
  appointment_not_attended: { patient: "The appointment was marked not attended", section: "case-appointments", action: "View appointments" },
};

export function CaseTimeline({ review }: { review: ReviewDetail }) {
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => fetchCaseTimeline(review.id, offset), [review.id, offset]);
  const { data, loading, error, refreshError, reload } = useLiveResource(load);
  const waiting = caseWaitingLabel({ ...review, unanswered_questions: data?.unanswered_questions ?? 0, latest_activity_at: null });
  return <section id="timeline" aria-labelledby="timeline-heading" className="scroll-mt-20"><GlassCard>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="timeline-heading" className="text-xl font-semibold">Case timeline</h2><Button variant="secondary" disabled={loading} onClick={reload}>Refresh timeline</Button></div>
    {review.is_patient ? <p className="mt-3 inline-block rounded-full bg-teal/10 px-3 py-1 text-sm font-semibold text-teal-deep">{waiting}</p> : null}
    <p className="mt-3 text-sm text-forest-900/80">Latest activity first. Only recorded events are shown; older records may have gaps. Times are shown in your device’s timezone.</p>
    {loading ? <p role="status" className="mt-4">Loading case timeline…</p> : null}
    {error ? <StateBanner tone="error">{error} <button className="underline" onClick={reload}>Try again</button></StateBanner> : null}
    {refreshError ? <p role="status" className="mt-3 text-sm text-amber-900">{refreshError}</p> : null}
    {data ? data.items.length ? <ol className="ds-timeline">{data.items.map(item => {
      const entry = events[item.kind] ?? { patient: "Case updated" };
      const Icon = item.kind.startsWith("appointment_") ? CalendarDays : ["question", "answer", "feedback", "correction"].includes(item.kind) ? MessageCircle : item.kind === "shared" ? Share2 : item.kind === "accepted" ? Check : item.kind === "started" ? Stethoscope : ClipboardList;
      return <li key={item.id} data-event={item.kind} className="break-words"><span className="ds-timeline-icon" aria-hidden="true"><Icon /></span>
        <time dateTime={item.occurred_at}>{new Date(item.occurred_at).toLocaleString()}</time>
        <p>{!review.is_patient && entry.doctor ? entry.doctor : entry.patient}</p>
        {item.scheduled_at ? <p className="ds-scheduled">Scheduled appointment: {new Date(item.scheduled_at).toLocaleString()}</p> : null}
        {entry.section ? <Link to={{ pathname: `/app/reviews/${review.id}`, hash: `#${entry.section}` }} className="ds-link">{entry.action}</Link> : null}
      </li>;
    })}</ol> : <p className="mt-4 text-sm">No dated activity is available for this case yet.</p> : null}
    {data && (data.total > 30 || offset > 0) ? <div className="mt-5 flex flex-wrap items-center gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 30))}>Newer activity</Button><span className="text-xs">{Math.min(offset + 1, data.total)}–{Math.min(offset + 30, data.total)} of {data.total}</span><Button variant="secondary" disabled={offset + 30 >= data.total || loading} onClick={() => setOffset(value => value + 30)}>Older activity</Button></div> : null}
  </GlassCard></section>;
}
