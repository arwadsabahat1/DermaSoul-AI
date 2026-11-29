import { api } from "./client";
import type { DoctorReview, Page } from "./doctorReviews";
import type { AppointmentSlot } from "./reviewWorkflow";

export interface AttentionItem {
  id: string; kind: "question" | "feedback" | "correction"; review_id: string;
  doctor_name: string; question_count: number; created_at: string; notification_id: string | null;
}
export interface ActiveReview {
  id: string; doctor_name: string; status: DoctorReview["status"]; doctor_available: boolean;
  unanswered_questions: number; latest_activity_at: string | null;
}
export interface NextAppointment {
  id: string; review_id: string; status: "requested" | "confirmed"; doctor_name: string;
  starts_at: string; ends_at: string; mode: AppointmentSlot["mode"];
}
export interface PatientDashboard {
  unanswered_questions: number; new_feedback: number; active_review_count: number;
  attention: AttentionItem[]; active_reviews: ActiveReview[]; next_appointment: NextAppointment | null;
}
export interface TimelineEvent {
  id: string; kind: string; occurred_at: string; review_id: string; resource_id: string; scheduled_at: string | null;
}
export interface CaseTimelineData extends Page<TimelineEvent> { unanswered_questions: number }
export const fetchPatientDashboard = async () =>
  (await api.get<PatientDashboard>("/doctor-reviews/patient-dashboard")).data;
export const fetchCaseTimeline = async (id: string, offset = 0) =>
  (await api.get<CaseTimelineData>(`/doctor-reviews/cases/${id}/timeline`, { params: { offset, limit: 30 } })).data;

export function caseWaitingLabel(review: ActiveReview) {
  if (review.status === "withdrawn") return "Sharing stopped";
  if (review.status === "declined") return "Request declined";
  if (!review.doctor_available) return "Doctor currently unavailable";
  if (review.unanswered_questions && ["accepted", "in_review", "reviewed"].includes(review.status)) return "Waiting for your answer";
  if (["pending", "accepted", "in_review"].includes(review.status)) return "Waiting for the doctor";
  return "Feedback available · Follow-up open";
}
