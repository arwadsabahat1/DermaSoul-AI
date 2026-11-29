import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import type { Page, ReviewDetail } from "../api/doctorReviews";
import { availableSlots, getAppointments, requestAppointment, appointmentTime, type AppointmentSlot } from "../api/reviewWorkflow";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";
import { AppointmentCard } from "./AppointmentCard";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { useUnsavedChanges } from "../contexts/DraftContext";

export function CaseAppointments({ review }: { review: ReviewDetail }) {
  const [slotOffset, setSlotOffset] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [slotId, setSlotId] = useState(""); const [note, setNote] = useState(""); const [busy, setBusy] = useState(false);
  const allowed = review.is_patient && review.doctor_available && ["accepted", "in_review", "reviewed"].includes(review.status);
  useUnsavedChanges(allowed && Boolean(slotId || note));
  const load = useCallback(async () => {
    const [appointments, available] = await Promise.all([getAppointments(review.is_patient ? "patient" : "doctor", offset, review.id), allowed ? availableSlots(review.dermatologist_id, slotOffset) : Promise.resolve<Page<AppointmentSlot>>({ items: [], total: 0 })]);
    return { appointments, available };
  }, [review.id, review.dermatologist_id, review.is_patient, offset, slotOffset, allowed]);
  const { data, loading, error: loadError, refreshError, reload: refresh } = useLiveResource(load);
  const page = data?.appointments ?? { items: [], total: 0 };
  const slots = data?.available ?? { items: [], total: 0 };
  async function submit(event: FormEvent) {
    event.preventDefault(); if (!slotId || busy) return; setBusy(true); setError(null);
    try { await requestAppointment(review.id, slotId, note.trim()); setSlotId(""); setNote(""); refresh(); notifyCaseUpdated(); toast.success("Appointment requested. Wait for the doctor’s confirmation."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">Appointments for this case</h2><Button variant="secondary" disabled={loading} onClick={refresh}>Refresh appointments</Button></div>
    <p className="mt-2 text-sm text-forest-900/80">Times appear in your device’s timezone ({Intl.DateTimeFormat().resolvedOptions().timeZone}). A request reserves the slot and awaits the doctor’s confirmation.</p>
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {loadError ? <StateBanner tone="error">{loadError}</StateBanner> : null}
    {refreshError ? <p className="mt-3 text-sm text-amber-900">{refreshError}</p> : null}
    {loading ? <p className="mt-3" role="status">Loading appointments…</p> : !error && !loadError && !page.items.length ? <p className="mt-3 text-sm">No appointments for this case yet.</p> : null}
    {!loading && !error && !loadError ? <ul className="mt-4 space-y-3">{page.items.map(row => <AppointmentCard key={row.id} row={row} onChanged={refresh} />)}</ul> : null}
    {page.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous appointments</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next appointments</Button></div> : null}
    {allowed && !loading && !error && !loadError ? slots.items.length ? <form onSubmit={event => void submit(event)} className="mt-5 space-y-3">
      <label className="block text-sm font-medium">Choose an appointment time<select required value={slotId} disabled={busy} onChange={event => setSlotId(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3"><option value="">Select an available time</option>{slots.items.map(slot => <option key={slot.id} value={slot.id}>{appointmentTime(slot)} · {slot.mode.replace("_", " ")}</option>)}</select></label>
      <label className="block text-sm font-medium">Appointment note (optional)<textarea value={note} disabled={busy} maxLength={1000} rows={2} onChange={event => setNote(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <Button type="submit" loading={busy} disabled={!slotId}>Request appointment</Button>
    </form> : <p className="mt-4 text-sm text-forest-900/80">Your doctor has no appointment times available in the app right now.</p> : null}
    {allowed && slots.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={slotOffset === 0 || loading} onClick={() => { setSlotId(""); setSlotOffset(value => Math.max(0, value - 20)); }}>Earlier slots</Button><Button variant="secondary" disabled={slotOffset + 20 >= slots.total || loading} onClick={() => { setSlotId(""); setSlotOffset(value => value + 20); }}>Later slots</Button></div> : null}
    <Link to={review.is_patient ? "/app/appointments" : "/app/appointments?doctor=1"} className="mt-4 inline-block text-sm font-semibold text-teal-deep underline">{review.is_patient ? "All my appointments" : "Manage appointments and availability"}</Link>
  </GlassCard>;
}
