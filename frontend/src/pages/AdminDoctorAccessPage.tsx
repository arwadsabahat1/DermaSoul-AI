import { useEffect, useState, type FormEvent } from "react";
import toast from "react-hot-toast";
import { approveDoctor, listDoctorAccess, revokeDoctor, type DoctorAccess } from "../api/doctorReviews";
import { fetchAdminDermatologistPage } from "../api/dermatologists";
import { Button } from "../components/ui/Button";
import { GlassCard } from "../components/ui/GlassCard";
import { StateBanner } from "../components/ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { useCatalog } from "../hooks/useCatalog";
import { CatalogPager } from "../components/ui/CatalogPager";

export function AdminDoctorAccessPage() {
  const [access, setAccess] = useState<DoctorAccess[]>([]);
  const [doctorSearch, setDoctorSearch] = useState("");
  const [selectedDoctorName, setSelectedDoctorName] = useState("");
  const directory = useCatalog(fetchAdminDermatologistPage, { search: doctorSearch, active_only: true });
  const doctors = directory.items;
  const [doctorId, setDoctorId] = useState("");
  const [email, setEmail] = useState("");
  const [reference, setReference] = useState("");
  const [verified, setVerified] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function load() {
    setAccess(await listDoctorAccess()); directory.reload();
  }
  useEffect(() => {
    let cancelled = false;
    listDoctorAccess().then(rows => {
      if (!cancelled) setAccess(rows);
    }).catch(e => { if (!cancelled) setError(getApiErrorMessage(e)); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy || !verified) return;
    setBusy(true); setError(null);
    try {
      await approveDoctor({ dermatologist_id: doctorId, account_email: email.trim(), credential_reference: reference.trim(), credentials_verified: true });
      setDoctorId(""); setEmail(""); setReference(""); setVerified(false);
      await load(); toast.success("Doctor account approved. Existing account roles were preserved.");
    } catch (e) { setError(getApiErrorMessage(e, "Could not approve doctor access.")); }
    finally { setBusy(false); }
  }
  async function revoke(row: DoctorAccess) {
    if (!window.confirm(`Stop ${row.doctor_name} from accessing shared cases? Their normal account stays available.`)) return;
    setBusy(true); setError(null);
    try { await revokeDoctor(row.id); await load(); toast.success("Doctor access revoked."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <div className="space-y-5">
    <GlassCard><h2 className="text-xl font-semibold">Approve a dermatologist account</h2>
      <p className="mt-2 text-sm text-forest-900/80">First add the dermatologist listing and ask the doctor to register using their own email. Independently verify their identity, professional registration and ownership of that account before approving access. Enter your verification reference below; these details stay in the admin area.</p>
      <p className="mt-2 text-sm text-forest-900/80">Approval grants access to cases patients share with this doctor. Existing user and admin roles stay unchanged.</p>
      <form onSubmit={event => void submit(event)} className="mt-5 space-y-4">
        <label className="block text-sm font-medium">Search dermatologist listings<input type="search" maxLength={200} value={doctorSearch} disabled={busy} onChange={event => setDoctorSearch(event.target.value)} className="mt-1 w-full rounded-xl ds-input p-3" /></label>
        <CatalogPager {...directory} onPageChange={directory.setOffset} />
        {directory.error ? <StateBanner tone="error">{directory.error} <button type="button" onClick={directory.reload} className="underline">Retry listings</button></StateBanner> : null}
        <label className="block text-sm font-medium">Dermatologist listing
          <select required value={doctorId} onChange={event => { setDoctorId(event.target.value); setSelectedDoctorName(doctors.find(row => row.id === event.target.value)?.full_name ?? ""); }} disabled={busy || loading || directory.loading} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3">
            <option value="">Select an active listing</option>{doctorId && !doctors.some(row => row.id === doctorId) ? <option value={doctorId}>{selectedDoctorName || "Selected listing"}</option> : null}{doctors.filter(row => row.is_active).map(row => <option key={row.id} value={row.id}>{row.full_name}</option>)}
          </select>
        </label>
        <label className="block text-sm font-medium">Doctor’s registered account email<input required type="email" maxLength={255} value={email} disabled={busy} onChange={event => setEmail(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
        <label className="block text-sm font-medium">Registration and verification reference<textarea required minLength={3} maxLength={500} rows={3} value={reference} disabled={busy} onChange={event => setReference(event.target.value)} placeholder="Registration authority and number, identity/account checks, verification date" className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
        <label className="flex items-start gap-3 text-sm"><input required type="checkbox" checked={verified} disabled={busy} onChange={event => setVerified(event.target.checked)} className="mt-1" /><span>I have verified this dermatologist’s identity, credentials and ownership of the account above.</span></label>
        <Button type="submit" loading={busy} disabled={loading || !doctorId || !verified}>Approve doctor access</Button>
      </form>
    </GlassCard>
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    <GlassCard><h2 className="text-xl font-semibold">Doctor account access</h2>
      {loading ? <p role="status" className="mt-4">Loading…</p> : !access.length ? <p className="mt-4 text-sm">No doctor accounts have been approved yet.</p> : <ul className="mt-4 space-y-3">{access.map(row => <li key={row.id} className="rounded-xl border border-card-border p-4">
        <div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0"><p className="font-semibold">{row.doctor_name}</p><p className="break-all text-sm">{row.account_email}</p><p className="mt-1 text-sm">{row.available ? "Approved and available" : row.is_active ? "Approved; account or listing is disabled" : "Access revoked"}</p></div>
          {row.is_active ? <Button variant="danger" disabled={busy} onClick={() => void revoke(row)}>Revoke access</Button> : <Button variant="secondary" disabled={busy} onClick={() => { setDoctorId(row.dermatologist_id); setSelectedDoctorName(row.doctor_name); setEmail(row.account_email ?? ""); setReference(row.credential_reference ?? ""); setVerified(false); window.scrollTo(0, 0); }}>Review approval again</Button>}
        </div><p className="mt-3 whitespace-pre-wrap break-words text-sm text-forest-900/80">{row.credential_reference}</p>
      </li>)}</ul>}
    </GlassCard>
  </div>;
}
