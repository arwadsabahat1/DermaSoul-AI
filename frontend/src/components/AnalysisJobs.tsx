import { useCallback } from "react";
import { Link } from "react-router-dom";
import { fetchAnalysisJobs, type AnalysisJob } from "../api/diagnosis";
import { useLiveResource } from "../hooks/useLiveResource";
import { GlassCard } from "./ui/GlassCard";
import { Button } from "./ui/Button";
import { StateBanner } from "./ui/StateBanner";
import { Check, Clock3, LoaderCircle, TriangleAlert } from "lucide-react";

export const analysisStatusLabel = (status: AnalysisJob["status"]) => ({ queued: "Queued", processing: "Processing", completed: "Completed", failed: "Could not complete" })[status];

export function AnalysisJobs({ onSelect, revision = 0 }: { onSelect?: (job: AnalysisJob) => void; revision?: number }) {
  const load = useCallback(() => { void revision; return fetchAnalysisJobs(); }, [revision]);
  const { data, loading, error, refreshError, reload } = useLiveResource(load);
  return <GlassCard>
    <div className="ds-card-heading"><h2>Your analyses</h2><Button variant="ghost" onClick={reload}>Refresh analyses</Button></div>
    {loading ? <p className="mt-3 text-sm" role="status">Loading analysis requests…</p> : null}
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    {data && !data.items.length ? <p className="mt-3 text-sm text-forest-900/80">No recent analysis requests. Start one with a photo and your symptoms.</p> : null}
    {data?.items.length ? <ul className="mt-3 divide-y divide-card-border">{data.items.slice(0, 5).map(job => <li key={job.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="ds-job-status" data-status={job.status}><span className="ds-job-icon" aria-hidden="true">{job.status === "completed" ? <Check /> : job.status === "processing" ? <LoaderCircle className="animate-spin" /> : job.status === "failed" ? <TriangleAlert /> : <Clock3 />}</span><div><p className="font-semibold">{analysisStatusLabel(job.status)}</p><p className="mt-1 text-xs text-forest-900/80">Submitted {new Date(job.created_at).toLocaleString()}</p></div></div>
      {job.consultation_id ? <Link className="text-sm font-semibold text-teal-deep underline" to={`/app/consultations/${job.consultation_id}`}>Open assessment</Link>
        : onSelect ? <Button variant="ghost" onClick={() => onSelect(job)}>View progress</Button>
        : <Link className="text-sm font-semibold text-teal-deep underline" to={`/app/analyze?job=${encodeURIComponent(job.id)}`}>View progress</Link>}
    </li>)}</ul> : null}
  </GlassCard>;
}
