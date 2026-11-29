import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import { availableReviewDoctors, createReview, listReviews, reviewStatusLabel, type DoctorReview, type ReviewDoctor } from "../api/doctorReviews";
import { getApiErrorMessage } from "../lib/errors";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";

export function DoctorReviewRequest({ consultationId }: { consultationId: string }) {
  const [doctors, setDoctors] = useState<ReviewDoctor[]>([]);
  const [requests, setRequests] = useState<DoctorReview[]>([]);
  const [doctorId, setDoctorId] = useState("");
  const [message, setMessage] = useState("");
  const [consent, setConsent] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([availableReviewDoctors(), listReviews("sent", 0, consultationId)]).then(([available, page]) => {
      if (!cancelled) { setDoctors(available); setRequests(page.items); }
    }).catch(e => { if (!cancelled) setError(getApiErrorMessage(e, "Could not load doctor reviews.")); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [consultationId, attempt]);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!consent || !doctorId || busy) return;
    setBusy(true); setError(null);
    try {
      const row = await createReview({ consultation_id: consultationId, dermatologist_id: doctorId, patient_message: message.trim(), consent: true });
      setRequests(rows => [row, ...rows]); setDoctorId(""); setMessage(""); setConsent(false);
      toast.success("Request saved. The dermatologist has an in-app notification.");
    } catch (e) { setError(getApiErrorMessage(e, "Could not send the request.")); }
    finally { setBusy(false); }
  }
  const choices = doctors.filter(doctor => !requests.some(row => row.dermatologist_id === doctor.id));
  return <GlassCard>
    <h2 className="text-xl font-semibold">Request a dermatologist review</h2>
    <p className="mt-2 text-sm text-forest-900/80">Share this saved assessment with an approved dermatologist. This service is not monitored for emergencies; follow any urgent guidance above.</p>
    {loading ? <p className="mt-4 text-sm" role="status">Loading review options…</p> : null}
    {error ? <div className="mt-4"><StateBanner tone="error">{error}</StateBanner><Button variant="secondary" onClick={() => setAttempt(value => value + 1)}>Reload review options</Button></div> : null}
    {!loading && !error && !doctors.length ? <p className="mt-4 text-sm text-forest-900/80">No approved doctors are currently accepting reviews in the app. You can still use the dermatologist directory to contact a provider.</p> : null}
    {!loading && !error && choices.length > 0 ? <form onSubmit={event => void submit(event)} className="mt-5 space-y-4">
      <label className="block text-sm font-medium">Choose dermatologist
        <select required disabled={busy} value={doctorId} onChange={event => setDoctorId(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3">
          <option value="">Select a doctor</option>
          {choices.map(doctor => <option key={doctor.id} value={doctor.id}>{doctor.full_name}{doctor.city ? ` · ${doctor.city}` : ""}</option>)}
        </select>
      </label>
      <label className="block text-sm font-medium">Your question (optional)
        <textarea value={message} disabled={busy} maxLength={2000} rows={3} onChange={event => setMessage(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" />
      </label>
      <label className="flex items-start gap-3 text-sm text-forest-900/80">
        <input type="checkbox" required disabled={busy} checked={consent} onChange={event => setConsent(event.target.checked)} className="mt-1 shrink-0" />
        <span>I agree to share my name, this assessment’s image, symptoms, duration, severity, recorded medical history, AI results and this question with the selected doctor. My other consultations and account profile are not shared. I can stop access later.</span>
      </label>
      <Button type="submit" loading={busy} disabled={!doctorId || !consent}>Send for review</Button>
    </form> : null}
    {requests.length ? <ul className="mt-5 space-y-2">{requests.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-page p-3 text-sm">
      <span>{row.doctor_name} · {reviewStatusLabel(row.status)}</span>
      <Link className="font-semibold text-teal-deep underline" to={`/app/reviews/${row.id}`}>View request</Link>
    </li>)}</ul> : null}
    <Link to="/app/reviews" className="mt-4 inline-block text-sm font-semibold text-teal-deep underline">All my reviews</Link>
  </GlassCard>;
}
