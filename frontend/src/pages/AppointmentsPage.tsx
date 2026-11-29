import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import toast from "react-hot-toast";
import { reviewWorkspace } from "../api/doctorReviews";
import { getAppointments, mySlots, publishSlot, removeSlot, appointmentTime, type AppointmentSlot } from "../api/reviewWorkflow";
import { AppointmentCard } from "../components/AppointmentCard";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { PageHeader } from "../components/ui/PageHeader";
import { StateBanner } from "../components/ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { useLiveResource } from "../hooks/useLiveResource";
import { useUnsavedChanges } from "../contexts/DraftContext";

function AvailabilityManager() {
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false); const [actionError, setError] = useState<string | null>(null);
  const load = useCallback(() => mySlots(offset), [offset]);
  const { data, loading, error: loadError, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const error = actionError ?? loadError;
  const [start, setStart] = useState(""); const [end, setEnd] = useState(""); const [mode, setMode] = useState<AppointmentSlot["mode"]>("in_person"); const [location, setLocation] = useState("");
  useUnsavedChanges(Boolean(start || end || location));
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy) return; setBusy(true); setError(null);
    try {
      const starts = new Date(start); const ends = new Date(end);
      if (!Number.isFinite(starts.getTime()) || !Number.isFinite(ends.getTime())) throw new Error("Choose valid start and end times.");
      await publishSlot({ starts_at: starts.toISOString(), ends_at: ends.toISOString(), mode, location: location.trim() });
      setStart(""); setEnd(""); setOffset(0); reload(); toast.success("Appointment time published.");
    } catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function remove(row: AppointmentSlot) {
    if (busy || !window.confirm("Remove this available appointment time?")) return;
    setBusy(true); setError(null);
    try { await removeSlot(row.id); reload(); toast.success("Appointment time removed."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <h2 className="text-xl font-semibold">Publish your appointment availability</h2>
    <p className="mt-2 text-sm text-forest-900/80">Enter times in your device’s timezone ({Intl.DateTimeFormat().resolvedOptions().timeZone}). Each slot must last 15–180 minutes and start within the next 180 days.</p>
    <form onSubmit={event => void submit(event)} className="mt-4 space-y-4">
      <div className="grid gap-4 sm:grid-cols-2"><label className="block min-w-0 text-sm font-medium">Appointment start<input required type="datetime-local" disabled={busy} value={start} onChange={event => setStart(event.target.value)} className="mt-1 w-full min-w-0 rounded-xl border border-card-border bg-white p-3" /></label>
        <label className="block min-w-0 text-sm font-medium">Appointment end<input required type="datetime-local" disabled={busy} value={end} onChange={event => setEnd(event.target.value)} className="mt-1 w-full min-w-0 rounded-xl border border-card-border bg-white p-3" /></label></div>
      <label className="block text-sm font-medium">Visit type<select value={mode} disabled={busy} onChange={event => setMode(event.target.value as AppointmentSlot["mode"])} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3"><option value="in_person">In person</option><option value="video">Video appointment</option><option value="phone">Phone appointment</option></select></label>
      <label className="block text-sm font-medium">Clinic location or general visit instructions<input value={location} disabled={busy} maxLength={300} onChange={event => setLocation(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <p className="text-xs text-forest-900/80">Patients can see these general instructions when viewing the slot. Share private call details in the appointment confirmation note.</p>
      <Button type="submit" loading={busy}>Publish appointment time</Button>
    </form>
    {error ? <div className="mt-4"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    <h3 className="mt-6 font-semibold">Your future slots</h3>
    {loading ? <p role="status" className="mt-3">Loading availability…</p> : !error && !page.items.length ? <p className="mt-3 text-sm">No future slots published.</p> : null}
    {!loading && !error ? <ul className="mt-3 space-y-2">{page.items.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-card-border p-3"><div className="min-w-0"><p className="text-sm font-medium">{appointmentTime(row)}</p><p className="text-sm capitalize">{row.mode.replace("_", " ")}</p></div><Button variant="secondary" disabled={busy} onClick={() => void remove(row)}>Remove slot</Button></li>)}</ul> : null}
    {page.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous slots</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next slots</Button></div> : null}
  </GlassCard>;
}

export function AppointmentsPage() {
  const [params, setParams] = useSearchParams(); const doctorView = params.get("doctor") === "1";
  const [doctorName, setDoctorName] = useState<string | null>(null);
  const [offset, setOffset] = useState(0); const [attempt, setAttempt] = useState(0);
  const load = useCallback(() => getAppointments(doctorView ? "doctor" : "patient", offset), [doctorView, offset]);
  const { data, loading, error, refreshError, reload } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  useEffect(() => {
    let cancelled = false;
    reviewWorkspace().then(data => { if (!cancelled) setDoctorName(data.doctor?.doctor_name ?? null); }).catch(() => {});
    return () => { cancelled = true; };
  }, [attempt]);
  const refresh = () => { reload(); setAttempt(value => value + 1); };
  function tab(doctor: boolean) { setOffset(0); setParams(doctor ? { doctor: "1" } : {}); }
  return <div className="space-y-5 pb-10">
    <PageHeader eyebrow="Appointments" title={doctorView ? "Doctor appointment schedule" : "My appointments"} description="View appointment requests and confirmations. All times are shown in your device’s timezone." />
    <div className="flex flex-wrap items-center gap-3"><Button variant={doctorView ? "secondary" : "primary"} onClick={() => tab(false)}>My appointments</Button>{doctorName || doctorView ? <Button variant={doctorView ? "primary" : "secondary"} onClick={() => tab(true)}>Doctor schedule</Button> : null}<Button variant="secondary" onClick={refresh}>Refresh schedule</Button><Link to="/app/reviews" className="text-sm font-semibold text-teal-deep underline">Reviews</Link></div>
    {doctorView && doctorName ? <AvailabilityManager /> : null}
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {refreshError ? <StateBanner tone="info">{refreshError}</StateBanner> : null}
    <GlassCard><h2 className="text-xl font-semibold">{doctorView ? "Patient appointments" : "Your appointment requests"}</h2>
      {loading ? <p role="status" className="mt-4">Loading appointments…</p> : !error && !page.items.length ? <p className="mt-4 text-sm">No appointments yet. Patients can request a time from an accepted shared case.</p> : null}
      {!loading && !error ? <ul className="mt-4 space-y-3">{page.items.map(row => <AppointmentCard key={row.id + row.status} row={row} onChanged={refresh} />)}</ul> : null}
      {page.total > 20 ? <div className="mt-4 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous appointments</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next appointments</Button></div> : null}
    </GlassCard>
  </div>;
}
