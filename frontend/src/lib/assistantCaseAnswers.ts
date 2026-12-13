import type { CaseContext } from "../api/assistantCase";
import type { AssistantReply } from "./assistantConversation";
import { normaliseAssistantQuestion } from "./assistantLanguage";

const questions = {
  summary: "Explain selected case", next: "What happens next in my case?", questions: "Does my selected case need an answer?",
  feedback: "Is feedback published for my selected case?", appointments: "Show appointments for my selected case",
} as const;
export type CaseTopic = keyof typeof questions;
export function getCaseChoice(id: string): string | null {
  const key = id.startsWith("case:") ? id.slice(5) : "";
  return Object.hasOwn(questions, key) ? questions[key as CaseTopic] : null;
}
export function caseTopic(question: string): CaseTopic | null {
  const q = normaliseAssistantQuestion(question);
  const entry = Object.entries(questions).find(([, value]) => normaliseAssistantQuestion(value) === q);
  if (entry) return entry[0] as CaseTopic;
  if (/^(please )?(explain|summarize|summarise)( my| the)?( selected| shared)? case( status)?$/.test(q)) return "summary";
  if (/^(what happens next|what should i do next|who is my case waiting for)( in my case)?$/.test(q)) return "next";
  if (/^(does my case need an answer|are there unanswered questions|where do i answer the doctor|how do i answer for this case)$/.test(q)) return "questions";
  if (/^(has the doctor replied|is my case feedback ready|where can i read feedback for this case)$/.test(q)) return "feedback";
  if (/^(is my case appointment confirmed|show (my|the|this) case appointments|can i (book|cancel) an appointment for this case)$/.test(q)) return "appointments";
  return null;
}
export function selectedCaseAction(id: string, selected: { kind?: string; id: string; scope?: string } | null) {
  if (selected?.kind !== "case" || !/^[a-zA-Z0-9-]{1,80}$/.test(selected.id)) return undefined;
  const actions: Record<string, { label: string; anchor: string }> = {
    "case-open": { label: "Open selected case", anchor: "" },
    "case-questions": { label: "Open case questions", anchor: "#questions" },
    "case-feedback": { label: "Read case feedback", anchor: "#feedback" },
    "case-appointments": { label: "Open case appointments", anchor: "#case-appointments" },
  };
  if (!Object.hasOwn(actions, id)) return undefined;
  return { label: actions[id].label, to: `/app/reviews/${encodeURIComponent(selected.id)}${selected.scope === "received" ? "?inbox=1" : ""}${actions[id].anchor}` };
}
const date = (value: string | null) => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : "Date not recorded";
export function explainCase(topic: CaseTopic, c: CaseContext | null): AssistantReply {
  if (!c) return { text: "Choose ‘Use a shared case’ and explicitly select a case first. I do not attach the case on your screen or look up a case ID from your message.", kind: "case" };
  const open = c.doctor_available && ["accepted", "in_review", "reviewed"].includes(c.status);
  const patient = c.viewer_role === "patient";
  const status = { pending: "Awaiting the doctor's decision", accepted: "Accepted by the doctor", in_review: "Review in progress", reviewed: "Reviewed", declined: "Request declined" };
  let next: string;
  if (!c.doctor_available) next = "The assigned doctor's access is unavailable. Existing records can be read on the case page, but new questions, answers and bookings are not currently available.";
  else if (c.status === "declined") next = "This request was declined. Open the case to read the recorded reason. New answers, progress updates and appointment requests are not available for this case.";
  else if (c.status === "pending") next = patient ? "Waiting for the doctor to accept or decline the request. Questions, updates and appointment requests become available only after acceptance." : "Open the case to accept or decline the request using its existing controls.";
  else if (c.unanswered_questions > 0) next = patient ? "Your answer is needed. Open Case questions and answer in the existing form. The assistant has not read or submitted those answers." : "Waiting for the patient to answer the recorded questions. You can review the question thread on the case page.";
  else if (c.status === "accepted") next = patient ? "Waiting for the doctor to start the review. You can open the case for progress updates and available appointment times." : "Open the case and use Start review when ready.";
  else if (c.status === "in_review") next = patient ? "Waiting for the doctor's review. Check the case for updates; this assistant cannot promise a response time." : "Open the case and complete the existing review form to publish feedback.";
  else next = c.has_feedback ? "Published feedback is available. Open Doctor feedback to read the original text and any dated corrections; this assistant does not interpret or rewrite clinical advice." : "The status says reviewed but feedback text is unavailable. Open the case to check the record; do not assume advice has been read.";
  const lines = [`Selected shared case · ${date(c.created_at)}`, `Checked ${date(c.checked_at)}. This is a snapshot, not a live reservation or clinical assessment.`, `Status: ${status[c.status] ?? "Unrecognised; open the case to check."}`];
  const actions = new Set<string>();
  if (topic === "summary" || topic === "next") { lines.push(next); actions.add(open && c.unanswered_questions > 0 ? "case-questions" : c.has_feedback ? "case-feedback" : "case-open"); }
  if (["summary", "questions"].includes(topic)) {
    lines.push(`${c.unanswered_questions} recorded unanswered question(s). ${open ? (patient ? "Answer eligible questions on the case page." : "The patient answers on the case page.") : "New answers are not available in the current case state."}`); actions.add("case-questions");
  }
  if (["summary", "feedback"].includes(topic)) {
    lines.push(c.has_feedback ? `Published feedback is available${c.reviewed_at ? `, dated ${date(c.reviewed_at)}` : ""}. Read it on the case page, including any corrections.` : "No published feedback text is recorded for this case yet. A confirmed appointment does not itself mean a review was published.");
    if (c.has_feedback) actions.add("case-feedback"); else actions.add("case-open");
  }
  if (["summary", "appointments"].includes(topic)) {
    const meanings = { requested: "Awaiting confirmation; this is not confirmed", confirmed: "Confirmed", declined: "Declined", cancelled: "Cancelled", completed: "Recorded as completed", expired: "Recorded as expired", not_attended: "Recorded as not attended" };
    lines.push(`${c.appointment_total} appointment record(s). Showing ${c.appointments.length}; open the case for the full list. Times use your device's timezone.`);
    for (const row of c.appointments) {
      const future = Date.parse(row.starts_at) > Date.parse(c.checked_at);
      const ended = Date.parse(row.ends_at) <= Date.parse(c.checked_at);
      const active = ["requested", "confirmed"].includes(row.status);
      lines.push(`${date(row.starts_at)} – ${date(row.ends_at)} · ${row.mode.replace("_", " ")} · ${meanings[row.status] ?? "Unrecognised status"}.${active && !future ? (ended ? " Scheduled time has passed; this does not establish attendance or automatically change the status." : " Scheduled time has started.") : ""}${active && future ? " Cancellation uses the existing appointment confirmation form." : ""}${!patient && row.status === "requested" && future ? " The doctor can confirm or decline in that form." : ""}`);
    }
    lines.push(open && patient ? "You can request an appointment on this case if the doctor has published an available slot. Availability and conflicts are checked by the booking form; no time has been reserved here." : "Open case appointments for the recorded bookings. This chat cannot create a booking or change its status."); actions.add("case-appointments");
  }
  lines.push("Nothing was sent, booked, cancelled, marked as read or changed. The destination page rechecks access and eligibility. Do not wait for a review in an emergency.");
  return { text: lines.join("\n\n"), kind: "case", actionIds: [...actions].slice(0,4), choiceIds: Object.keys(questions).filter(key => key !== topic).slice(0,4).map(key => `case:${key}`) };
}
