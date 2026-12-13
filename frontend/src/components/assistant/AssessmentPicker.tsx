import { useEffect, useState } from "react";
import { listAssistantAssessments } from "../../api/assistantContext";
import type { SelectedAssessment } from "../../lib/assistantTransport";

export function AssessmentPicker({ onSelect, onCancel }: { onSelect: (value: SelectedAssessment) => void; onCancel: () => void }) {
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [page, setPage] = useState<{ items: SelectedAssessment[]; total: number } | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController(); setPage(null); setError(false);
    listAssistantAssessments(offset, controller.signal).then(data => { if (!controller.signal.aborted) setPage(data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [offset, attempt]);
  return <section className="ds-assistant-picker" aria-label="Choose your saved assessment">
    <p>Select one of your saved assessments. Only saved predictions, scores, risk and caution notes are read. No photo, symptom notes, profile or doctor case is attached.</p>
    {!page && !error ? <p role="status">Loading your assessment dates…</p> : null}
    {error ? <p role="alert">Assessments are unavailable. No record has been attached. <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry list</button></p> : null}
    {page && !page.items.length ? <p>No saved assessments found.</p> : null}
    {page ? <ul>{page.items.map(row => <li key={row.id}><button type="button" onClick={() => onSelect(row)}>Use assessment from {Number.isNaN(new Date(row.created_at).getTime()) ? "date unavailable" : new Date(row.created_at).toLocaleString()} · {row.id.slice(0, 8)}</button></li>)}</ul> : null}
    <div className="ds-assistant-actions">
      {offset > 0 ? <button type="button" disabled={!page} onClick={() => setOffset(value => Math.max(0, value - 10))}>Newer assessments</button> : null}
      {page && offset + 10 < page.total ? <button type="button" onClick={() => setOffset(value => value + 10)}>Older assessments</button> : null}
      <button type="button" onClick={onCancel}>Cancel selection</button>
    </div>
  </section>;
}
