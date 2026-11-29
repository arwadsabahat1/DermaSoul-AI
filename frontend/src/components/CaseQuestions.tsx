import { useCallback, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import toast from "react-hot-toast";
import type { ReviewDetail } from "../api/doctorReviews";
import { getQuestions, askQuestion, answerQuestion, type CaseQuestion } from "../api/reviewWorkflow";
import { notifyCaseUpdated, useLiveResource } from "../hooks/useLiveResource";
import { Button } from "./ui/Button";
import { GlassCard } from "./ui/GlassCard";
import { StateBanner } from "./ui/StateBanner";
import { getApiErrorMessage } from "../lib/errors";
import { useUnsavedChanges } from "../contexts/DraftContext";

function QuestionAnswer({ row, review, allowed, refresh }: { row: CaseQuestion; review: ReviewDetail; allowed: boolean; refresh: () => void }) {
  const [answer, setAnswer] = useState(""); const [busy, setBusy] = useState(false); const [error, setError] = useState<string | null>(null);
  useUnsavedChanges(!row.answer && allowed && Boolean(answer));
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy) return; setBusy(true); setError(null);
    try { await answerQuestion(review.id, row.id, answer.trim()); toast.success("Answer shared with your doctor."); refresh(); notifyCaseUpdated(); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <li className="rounded-xl border border-card-border p-4">
    <p className="text-xs text-forest-900/80">Doctor’s question · {new Date(row.created_at).toLocaleString()}</p>
    <p className="mt-2 whitespace-pre-wrap break-words font-medium">{row.question}</p>
    {row.answer ? <div className="mt-3 rounded-lg bg-page p-3"><p className="text-xs text-forest-900/80">Patient’s answer · {row.answered_at ? new Date(row.answered_at).toLocaleString() : ""}</p><p className="mt-1 whitespace-pre-wrap break-words text-sm">{row.answer}</p></div> : <p className="mt-2 text-sm text-forest-900/80">Awaiting the patient’s answer.</p>}
    {!row.answer && review.is_patient && allowed ? <form onSubmit={event => void submit(event)} className="mt-3 space-y-2">
      <label className="block text-sm">Your answer<textarea required minLength={1} maxLength={4000} rows={3} disabled={busy} value={answer} onChange={event => setAnswer(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label>
      <p className="text-xs text-forest-900/80">Answers are recorded once. Ask the doctor for another question if you need to clarify.</p>
      {error ? <StateBanner tone="error">{error}</StateBanner> : null}<Button type="submit" loading={busy}>Share answer</Button>
    </form> : null}
  </li>;
}

export function CaseQuestions({ review }: { review: ReviewDetail }) {
  const [offset, setOffset] = useState(0);
  const [params, setParams] = useSearchParams();
  const unanswered = review.is_patient && params.get("questions") === "unanswered";
  const load = useCallback(() => getQuestions(review.id, offset, unanswered), [review.id, offset, unanswered]);
  const { data, loading, error: loadError, refreshError, reload: refresh } = useLiveResource(load);
  const page = data ?? { items: [], total: 0 };
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState(""); const [busy, setBusy] = useState(false);
  const allowed = review.doctor_available && ["accepted", "in_review", "reviewed"].includes(review.status);
  useUnsavedChanges(!review.is_patient && allowed && Boolean(question));
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy) return; setBusy(true); setError(null);
    try { await askQuestion(review.id, question.trim()); setQuestion(""); setOffset(0); refresh(); notifyCaseUpdated(); toast.success("Question sent to the patient."); }
    catch (e) { setError(getApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <GlassCard>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">Case questions</h2><Button variant="secondary" disabled={loading} onClick={refresh}>Refresh questions</Button></div>
    <p className="mt-2 text-sm text-forest-900/80">The assigned doctor can ask for missing information here. Questions and answers stay with this shared case.</p>
    {review.is_patient ? <Button variant="ghost" onClick={() => { const next = new URLSearchParams(params); if (unanswered) next.delete("questions"); else next.set("questions", "unanswered"); setOffset(0); setParams(next); }}>{unanswered ? "Show all questions" : "Show unanswered questions"}</Button> : null}
    {loadError ? <StateBanner tone="error">{loadError}</StateBanner> : null}
    {refreshError ? <p className="mt-3 text-sm text-amber-900">{refreshError}</p> : null}
    {error ? <div className="mt-3"><StateBanner tone="error">{error}</StateBanner></div> : null}
    {loading ? <p className="mt-4" role="status">Loading questions…</p> : !error && !loadError && !page.items.length ? <p className="mt-4 text-sm">{unanswered ? "No unanswered questions. You’re up to date." : "No questions yet."}</p> : null}
    {!loading && !error && !loadError ? <ul className="mt-4 space-y-3">{page.items.map(row => <QuestionAnswer key={row.id} row={row} review={review} allowed={allowed} refresh={refresh} />)}</ul> : null}
    {page.total > 20 ? <div className="mt-3 flex gap-3"><Button variant="secondary" disabled={offset === 0 || loading} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous questions</Button><Button variant="secondary" disabled={offset + 20 >= page.total || loading} onClick={() => setOffset(value => value + 20)}>Next questions</Button></div> : null}
    {!review.is_patient && allowed ? <form onSubmit={event => void submit(event)} className="mt-5 space-y-3">
      <label className="block text-sm font-medium">Question for the patient<textarea required minLength={5} maxLength={2000} rows={3} disabled={busy} value={question} onChange={event => setQuestion(event.target.value)} className="mt-1 w-full rounded-xl border border-card-border bg-white p-3" /></label><Button type="submit" loading={busy}>Send question</Button>
    </form> : null}
  </GlassCard>;
}
