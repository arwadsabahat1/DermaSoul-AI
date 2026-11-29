import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { listReviews, reviewWorkspace, reviewStatusLabel } from "../api/doctorReviews";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { PageHeader } from "../components/ui/PageHeader";
import { StateBanner } from "../components/ui/StateBanner";
import { useLiveResource } from "../hooks/useLiveResource";

export function DoctorReviewsPage() {
  const [params, setParams] = useSearchParams();
  const inbox = params.get("inbox") === "1";
  const [doctorName, setDoctorName] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const load = useCallback(() => listReviews(inbox ? "received" : "sent", offset), [inbox, offset]);
  const { data, loading, error, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const refresh = () => { reload(); setAttempt(value => value + 1); };
  useEffect(() => {
    let cancelled = false;
    reviewWorkspace().then(data => { if (!cancelled) setDoctorName(data.doctor?.doctor_name ?? null); }).catch(() => {});
    return () => { cancelled = true; };
  }, [attempt]);
  function changeTab(received: boolean) { setOffset(0); setParams(received ? { inbox: "1" } : {}); }
  return <div className="space-y-5 pb-10">
    <PageHeader eyebrow="Dermatologist reviews" title={inbox ? "Doctor case inbox" : "My review requests"} description={inbox ? `Review the assessments patients have shared with you${doctorName ? `, ${doctorName}` : ""}.` : "Track your requests and read feedback from your dermatologist."} />
    <div className="flex flex-wrap items-center gap-3">
      <Button variant={inbox ? "secondary" : "primary"} onClick={() => changeTab(false)}>My requests</Button>
      {doctorName || inbox ? <Button variant={inbox ? "primary" : "secondary"} onClick={() => changeTab(true)}>Doctor inbox</Button> : null}
      <Button variant="secondary" onClick={refresh}>Refresh</Button>
      <Link className="text-sm font-semibold text-teal-deep underline" to="/app/notifications">Notifications</Link>
      <Link className="text-sm font-semibold text-teal-deep underline" to={inbox ? "/app/appointments?doctor=1" : "/app/appointments"}>Appointments</Link>
    </div>
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    {loading ? <p role="status">Loading requests…</p> : !error && !page.items.length ? <GlassCard><p>{inbox ? "No assessments are currently shared with you." : "You haven’t requested a review yet. Open a saved consultation and choose Send for review."}</p><Link className="mt-3 inline-block font-semibold text-teal-deep underline" to="/app/consultations">Open consultation history</Link></GlassCard> : null}
    {!loading && !error ? page.items.map(row => <GlassCard key={row.id}>
      <div className="flex flex-wrap items-start justify-between gap-3"><div>
        <h2 className="text-lg font-semibold">{inbox ? row.patient_name : row.doctor_name}</h2>
        <p className="mt-1 text-sm text-forest-900/80">Requested {new Date(row.created_at).toLocaleString()}</p>
      </div><span className="rounded-full bg-teal/10 px-3 py-1 text-sm font-medium">{reviewStatusLabel(row.status)}</span></div>
      {row.patient_message ? <p className="mt-3 whitespace-pre-wrap break-words text-sm">{row.patient_message}</p> : null}
      <Link to={`/app/reviews/${row.id}`} className="mt-4 inline-block font-semibold text-teal-deep underline">{inbox && row.status === "pending" ? "Open and review" : "View request"}</Link>
    </GlassCard>) : null}
    {!error && page.total > 20 ? <div className="flex flex-wrap items-center gap-3"><Button variant="secondary" disabled={loading || offset === 0} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous</Button><span className="text-sm">{offset + 1}–{Math.min(offset + 20, page.total)} of {page.total}</span><Button variant="secondary" disabled={loading || offset + 20 >= page.total} onClick={() => setOffset(value => value + 20)}>Next</Button></div> : null}
  </div>;
}
