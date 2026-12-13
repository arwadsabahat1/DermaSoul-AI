import { api } from "./client";

export type CaseScope = "sent" | "received";
export type CaseStatus = "pending" | "accepted" | "in_review" | "reviewed" | "declined";
export type CaseSelectionItem = { id: string; created_at: string; status: CaseStatus };
export type CaseContext = CaseSelectionItem & {
  viewer_role: "patient" | "doctor"; doctor_available: boolean; unanswered_questions: number;
  has_feedback: boolean; reviewed_at: string | null; checked_at: string;
  appointments: { status: "requested" | "confirmed" | "declined" | "cancelled" | "completed" | "expired" | "not_attended";
    starts_at: string; ends_at: string; mode: "in_person" | "video" | "phone" }[];
  appointment_total: number;
};
const object = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const date = (value: unknown): value is string => typeof value === "string" && value.length <= 64 && Number.isFinite(Date.parse(value));
const count = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
function selectionItem(value: unknown): CaseSelectionItem {
  if (!object(value) || typeof value.id !== "string" || !/^[a-zA-Z0-9-]{1,80}$/.test(value.id) || !date(value.created_at)
    || typeof value.status !== "string" || !["pending", "accepted", "in_review", "reviewed", "declined"].includes(value.status)) throw new Error("Invalid case metadata");
  return { id: value.id, created_at: value.created_at, status: value.status as CaseStatus };
}
export async function listAssistantCases(scope: CaseScope, offset: number, signal: AbortSignal) {
  const { data } = await api.get<unknown>("/doctor-reviews/assistant-selection", { params: { scope, offset }, signal });
  if (!object(data) || !Array.isArray(data.items) || data.items.length > 10 || !count(data.total)) throw new Error("Invalid case list");
  return { items: data.items.map(selectionItem), total: data.total };
}
export async function fetchAssistantCase(id: string, signal: AbortSignal) {
  const { data } = await api.get<unknown>(`/doctor-reviews/cases/${encodeURIComponent(id)}/assistant-context`, { signal });
  const item = selectionItem(data);
  if (!object(data) || typeof data.viewer_role !== "string" || !["patient", "doctor"].includes(data.viewer_role) || typeof data.doctor_available !== "boolean"
    || !count(data.unanswered_questions) || typeof data.has_feedback !== "boolean" || !(data.reviewed_at === null || date(data.reviewed_at))
    || !date(data.checked_at) || !Array.isArray(data.appointments) || data.appointments.length > 5 || !count(data.appointment_total)) throw new Error("Invalid case context");
  const appointments = data.appointments.map(value => {
    if (!object(value) || !date(value.starts_at) || !date(value.ends_at)
      || typeof value.status !== "string" || !["requested", "confirmed", "declined", "cancelled", "completed", "expired", "not_attended"].includes(value.status)
      || typeof value.mode !== "string" || !["in_person", "video", "phone"].includes(value.mode)) throw new Error("Invalid appointment metadata");
    return { status: value.status, starts_at: value.starts_at, ends_at: value.ends_at, mode: value.mode } as CaseContext["appointments"][number];
  });
  return { ...item, viewer_role: data.viewer_role as CaseContext["viewer_role"], doctor_available: data.doctor_available,
    unanswered_questions: data.unanswered_questions, has_feedback: data.has_feedback, reviewed_at: data.reviewed_at,
    checked_at: data.checked_at, appointments, appointment_total: data.appointment_total } satisfies CaseContext;
}
