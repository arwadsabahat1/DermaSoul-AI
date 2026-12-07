import { useState } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import { appointmentTime, updateAppointment, type Appointment } from "../api/reviewWorkflow";
import { Button } from "./ui/Button";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";

export function AppointmentCard({ row, onChanged }: { row: Appointment; onChanged: () => void }) {
  const [note, setNote] = useState(""); const [busy, setBusy] = useState(false); const [error, setError] = useState<string | null>(null);
  const future = new Date(row.slot.starts_at).getTime() > Date.now();
  const ended = new Date(row.slot.ends_at).getTime() <= Date.now();
  const active = ["requested", "confirmed"].includes(row.status);
  async function change(status: Appointment["status"]) {
    if (busy) return;
    if (status === "declined" && note.trim().length < 5) { setError("Enter a reason for declining (at least 5 characters)."); return; }
    if (status === "cancelled" && !window.confirm("Cancel this appointment? The other participant will be notified.")) return;
    if (status === "completed" && !window.confirm("Confirm that this appointment was completed?")) return;
    if (status === "expired" && !window.confirm("Close this unconfirmed request as expired? The patient will be notified and the appointment will remain in the history.")) return;
    if (status === "not_attended" && !window.confirm("Mark this appointment as not attended? The patient will be notified and the appointment will remain in the history.")) return;
    setBusy(true); setError(null);
    try { await updateAppointment(row.id, status, note.trim()); toast.success("Appointment updated."); onChanged(); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <li className="rounded-xl border border-card-border bg-white/60 p-4">
    <div className="flex flex-wrap items-start justify-between gap-2"><div><p className="font-semibold">{row.is_patient ? row.doctor_name : row.patient_name}</p><p className="mt-1 text-sm">{appointmentTime(row.slot)}</p></div><span className="rounded-full bg-teal/10 px-3 py-1 text-sm capitalize">{row.status === "requested" ? "Awaiting confirmation" : row.status.replaceAll("_", " ")}</span></div>
    <p className="mt-2 text-sm capitalize">{row.slot.mode.replace("_", " ")}{row.slot.location ? ` · ${row.slot.location}` : ""}</p>
    {row.patient_note ? <p className="mt-3 whitespace-pre-wrap break-words text-sm"><strong>Patient note:</strong> {row.patient_note}</p> : null}
    {row.doctor_note ? <p className="mt-2 whitespace-pre-wrap break-words text-sm"><strong>Doctor note:</strong> {row.doctor_note}</p> : null}
    {row.case_shared ? <Link to={`/app/reviews/${row.review_id}`} className="mt-3 inline-block text-sm font-semibold text-teal-deep underline">Open shared case</Link> : <p className="mt-2 text-sm text-forest-900/80">Sharing has ended for this case.</p>}
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {active && !future ? <p className="mt-3 text-sm text-forest-900/80">{ended ? (row.status === "requested" ? "This time has passed without confirmation. The doctor can close this request as expired." : "This time has passed. The doctor can record whether the appointment was completed or not attended.") : "This appointment has started. Its outcome can be recorded after the scheduled end."}</p> : null}
    {!row.is_patient && active && (future || ended) ? <label className="mt-3 block text-sm font-medium">Note to patient (required when declining)<textarea value={note} disabled={busy} maxLength={1000} rows={2} onChange={event => setNote(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label> : null}
    <div className="mt-3 flex flex-wrap gap-2">
      {!row.is_patient && row.status === "requested" && future ? <><Button disabled={busy} onClick={() => void change("confirmed")}>Confirm appointment</Button><Button variant="secondary" disabled={busy} onClick={() => void change("declined")}>Decline appointment</Button></> : null}
      {active && future ? <Button variant="secondary" disabled={busy} onClick={() => void change("cancelled")}>Cancel appointment</Button> : null}
      {!row.is_patient && row.status === "confirmed" && ended ? <Button disabled={busy} onClick={() => void change("completed")}>Mark completed</Button> : null}
      {!row.is_patient && row.status === "requested" && ended ? <Button variant="secondary" disabled={busy} onClick={() => void change("expired")}>Mark expired</Button> : null}
      {!row.is_patient && row.status === "confirmed" && ended ? <Button variant="secondary" disabled={busy} onClick={() => void change("not_attended")}>Mark not attended</Button> : null}
    </div>
  </li>;
}
