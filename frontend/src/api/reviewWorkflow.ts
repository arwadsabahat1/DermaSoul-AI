import { api } from "./client";
import type { Page } from "./doctorReviews";

const root = "/doctor-reviews";
export interface CaseQuestion { id: string; question: string; answer: string | null; created_at: string; answered_at: string | null }
export interface ReviewCorrection { id: string; author_name: string; reason: string; correction: string; created_at: string }
export interface ProgressUpdate { id: string; symptoms: string; has_photo: boolean; created_at: string; consented_at: string }
export interface AppointmentSlot { id: string; dermatologist_id: string; starts_at: string; ends_at: string; mode: "in_person" | "video" | "phone"; location: string; is_active: boolean }
export interface Appointment { id: string; review_id: string; status: "requested" | "confirmed" | "declined" | "cancelled" | "completed" | "expired" | "not_attended"; doctor_name: string; patient_name: string; patient_note: string; doctor_note: string; is_patient: boolean; case_shared: boolean; slot: AppointmentSlot; created_at: string; updated_at: string }
export interface ActivityItem { id: string; actor_email: string | null; actor_role: string; action: string; review_id: string | null; resource_type: string; resource_id: string | null; created_at: string }
export interface DeliveryItem { id: string; kind: string; message: string; email_status: string; attempt_count: number; next_attempt_at: string | null; created_at: string }
export const setReviewStatus = async (id: string, status: "accepted" | "in_review" | "declined", reason = "") =>
  (await api.post(`${root}/cases/${id}/status`, { status, reason })).data;
export const getQuestions = async (id: string, offset = 0, unanswered = false) => (await api.get<Page<CaseQuestion>>(`${root}/cases/${id}/questions`, { params: { offset, limit: 20, unanswered } })).data;
export const askQuestion = async (id: string, question: string) => (await api.post<CaseQuestion>(`${root}/cases/${id}/questions`, { question })).data;
export const answerQuestion = async (id: string, questionId: string, answer: string) => (await api.post<CaseQuestion>(`${root}/cases/${id}/questions/${questionId}/answer`, { answer })).data;
export const getCorrections = async (id: string, offset = 0) => (await api.get<Page<ReviewCorrection>>(`${root}/cases/${id}/addenda`, { params: { offset, limit: 20 } })).data;
export const addCorrection = async (id: string, reason: string, correction: string) => (await api.post<ReviewCorrection>(`${root}/cases/${id}/addenda`, { reason, correction })).data;
export const getProgress = async (id: string, offset = 0) => (await api.get<Page<ProgressUpdate>>(`${root}/cases/${id}/progress`, { params: { offset, limit: 20 } })).data;
export const shareProgress = async (id: string, symptoms: string, photo: File | null) => {
  const data = new FormData(); data.append("symptoms", symptoms); data.append("consent", "true");
  if (photo) data.append("photo", photo);
  return (await api.post<ProgressUpdate>(`${root}/cases/${id}/progress`, data)).data;
};
export const progressPhoto = async (id: string, progressId: string) => {
  const { data } = await api.get<Blob>(`${root}/cases/${id}/progress/${progressId}/image`, { responseType: "blob" });
  return URL.createObjectURL(data);
};
export const availableSlots = async (doctorId: string, offset = 0) => (await api.get<Page<AppointmentSlot>>(`${root}/slots`, { params: { dermatologist_id: doctorId, offset, limit: 20 } })).data;
export const mySlots = async (offset = 0) => (await api.get<Page<AppointmentSlot>>(`${root}/slots/mine`, { params: { offset, limit: 20 } })).data;
export const publishSlot = async (data: { starts_at: string; ends_at: string; mode: AppointmentSlot["mode"]; location: string }) => (await api.post<AppointmentSlot>(`${root}/slots`, data)).data;
export const removeSlot = async (id: string) => { await api.post(`${root}/slots/${id}/remove`); };
export const getAppointments = async (scope: "patient" | "doctor", offset = 0, reviewId?: string) => (await api.get<Page<Appointment>>(`${root}/appointments`, { params: { scope, offset, limit: 20, review_id: reviewId } })).data;
export const requestAppointment = async (reviewId: string, slotId: string, note: string) => (await api.post<Appointment>(`${root}/appointments`, { review_id: reviewId, slot_id: slotId, note })).data;
export const updateAppointment = async (id: string, status: Appointment["status"], note = "") => (await api.post<Appointment>(`${root}/appointments/${id}/status`, { status, note })).data;
export const getActivity = async (offset = 0, action = "") => (await api.get<Page<ActivityItem>>(`${root}/admin/activity`, { params: { offset, limit: 30, action: action || undefined } })).data;
export const getDelivery = async (offset = 0) => (await api.get<Page<DeliveryItem> & { counts: Record<string, number> }>(`${root}/admin/delivery`, { params: { offset, limit: 30 } })).data;
export const retryDelivery = async (id: string) => { await api.post(`${root}/admin/delivery/${id}/retry`); };
export const appointmentTime = (slot: AppointmentSlot) => `${new Date(slot.starts_at).toLocaleString()} – ${new Date(slot.ends_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
