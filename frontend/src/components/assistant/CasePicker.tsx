import { useEffect, useState } from "react";
import { listAssistantCases, type CaseScope, type CaseSelectionItem } from "../../api/assistantCase";
import type { SelectedCase } from "../../lib/assistantTransport";

export function CasePicker({ isDoctor, onSelect, onCancel }: { isDoctor: boolean; onSelect: (value: SelectedCase) => void; onCancel: () => void }) {
  const [scope, setScope] = useState<CaseScope>(isDoctor ? "received" : "sent");
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [page, setPage] = useState<{ items: CaseSelectionItem[]; total: number } | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController(); setPage(null); setError(false);
    listAssistantCases(scope, offset, controller.signal).then(data => { if (!controller.signal.aborted) setPage(data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [scope, offset, attempt]);
  return <section className="ds-assistant-picker" aria-label="Choose your shared case">
    <p>Select one shared case. Only its status, unanswered-question count, feedback availability and appointment status/times are read. No photos, symptoms, question text, answers or doctor advice are attached.</p>
    {isDoctor ? <div className="ds-assistant-actions" role="group" aria-label="Case selection scope">{(["sent", "received"] as CaseScope[]).map(value => <button key={value} type="button" aria-pressed={scope === value} onClick={() => { if (scope !== value) { setPage(null); setScope(value); setOffset(0); } }}>{value === "sent" ? "Cases I shared" : "Doctor inbox cases"}</button>)}</div> : null}
    {!page && !error ? <p role="status">Loading shared case dates…</p> : null}
    {error ? <p role="alert">Cases are unavailable. No case has been attached. <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry case list</button></p> : null}
    {page && !page.items.length ? <p>No accessible shared cases found in this scope. Withdrawn cases are not attached to chat.</p> : null}
    {page ? <ul>{page.items.slice(0,10).map(row => <li key={row.id}><button type="button" onClick={() => onSelect({ kind: "case", id: row.id, created_at: row.created_at, scope })}>Use case from {Number.isFinite(Date.parse(row.created_at)) ? new Date(row.created_at).toLocaleString() : "date unavailable"} · {row.status.replaceAll("_", " ")} · {row.id.slice(0,8)}</button></li>)}</ul> : null}
    <div className="ds-assistant-actions">
      {offset > 0 ? <button type="button" disabled={!page} onClick={() => { setPage(null); setOffset(value => Math.max(0,value-10)); }}>Newer cases</button> : null}
      {page && offset+10 < page.total ? <button type="button" onClick={() => { setPage(null); setOffset(value => value+10); }}>Older cases</button> : null}
      <button type="button" onClick={onCancel}>Cancel case selection</button>
    </div>
  </section>;
}
