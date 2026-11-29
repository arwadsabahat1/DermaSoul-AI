import { api } from "./client";

export interface DoctorAccess {
  id: string;
  dermatologist_id: string;
  doctor_name: string;
  is_active: boolean;
  available: boolean;
  approved_at: string;
  revoked_at: string | null;
  account_email?: string;
  credential_reference?: string;
}
export interface ReviewDoctor { id: string; full_name: string; clinic_name: string | null; city: string | null; specialties: string | null }
export interface DoctorReview {
  id: string;
  consultation_id: string;
  dermatologist_id: string;
  doctor_name: string;
  patient_name: string;
  patient_message: string;
  status: "pending" | "accepted" | "in_review" | "declined" | "reviewed" | "withdrawn";
  accepted_at: string | null;
  started_at: string | null;
  declined_at: string | null;
  decline_reason: string | null;
  assessment: string | null;
  advice: string | null;
  follow_up: string | null;
  consented_at: string;
  reviewed_at: string | null;
  withdrawn_at: string | null;
  created_at: string;
}
export interface SharedAssessment {
  id: string; created_at: string; symptoms: string; duration: string | null; severity: string | null;
  medical_history: string | null; predicted_disease: string; disease_confidence: number;
  predicted_skin_type: string; skin_type_confidence: number; risk_level: string; doctor_warning: string;
  red_flags: string[] | null; urgency_class: string | null; assessment_summary: string | null; ai_limitations: string | null;
}
export interface ReviewDetail extends DoctorReview { is_patient: boolean; doctor_available: boolean; has_image: boolean; consultation: SharedAssessment }
export interface ReviewNotification { id: string; review_id: string; message: string; read_at: string | null; created_at: string; email_status: string; target_path: string }
export interface Workspace { doctor: DoctorAccess | null; unread_count: number }
export interface Page<T> { total: number; items: T[] }
export const reviewStatusLabel = (status: DoctorReview["status"]) => ({ pending: "Awaiting acceptance", accepted: "Accepted", in_review: "Review in progress", declined: "Declined", reviewed: "Feedback available", withdrawn: "Sharing stopped" })[status];
const root = "/doctor-reviews";
export const reviewWorkspace = async () => (await api.get<Workspace>(`${root}/workspace`)).data;
export const availableReviewDoctors = async () => (await api.get<ReviewDoctor[]>(`${root}/available`)).data;
export const listDoctorAccess = async () => (await api.get<DoctorAccess[]>(`${root}/admin/access`)).data;
export const approveDoctor = async (data: { dermatologist_id: string; account_email: string; credential_reference: string; credentials_verified: true }) =>
  (await api.post<DoctorAccess>(`${root}/admin/access`, data)).data;
export const revokeDoctor = async (id: string) => { await api.delete(`${root}/admin/access/${id}`); };
export const listReviews = async (scope = "sent", offset = 0, consultationId?: string) =>
  (await api.get<Page<DoctorReview>>(`${root}/cases`, { params: { scope, offset, limit: 20, consultation_id: consultationId } })).data;
export const createReview = async (data: { consultation_id: string; dermatologist_id: string; patient_message: string; consent: true }) =>
  (await api.post<DoctorReview>(`${root}/cases`, data)).data;
export const fetchReview = async (id: string) => (await api.get<ReviewDetail>(`${root}/cases/${id}`)).data;
export const publishReview = async (id: string, data: { assessment: string; advice: string; follow_up: string }) =>
  (await api.post<DoctorReview>(`${root}/cases/${id}/review`, data)).data;
export const withdrawReview = async (id: string) => (await api.post<DoctorReview>(`${root}/cases/${id}/withdraw`)).data;
export const reviewNotifications = async (offset = 0) =>
  (await api.get<Page<ReviewNotification>>(`${root}/notifications`, { params: { limit: 20, offset } })).data;
export const readReviewNotification = async (id: string) => { await api.post(`${root}/notifications/${id}/read`); };
export const fetchReviewImage = async (id: string) => {
  const { data } = await api.get<Blob>(`${root}/cases/${id}/image`, { responseType: "blob" });
  return URL.createObjectURL(data);
};
