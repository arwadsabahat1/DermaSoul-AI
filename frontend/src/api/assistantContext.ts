import { api } from "./client";
import type { ConsultationListItem } from "../types/models";

export type AssessmentContext = Pick<ConsultationListItem, "id" | "created_at" | "predicted_disease" | "predicted_skin_type" | "risk_level"> & {
  disease_confidence: number | null; skin_type_confidence: number | null;
  doctor_warning: string | null; red_flags: string[] | null;
  recommendation_safety_note: string | null; allergy_filter_applied: string | null; ai_limitations: string | null;
};
export async function listAssistantAssessments(offset: number, signal: AbortSignal) {
  const { data } = await api.get<{ items: Pick<ConsultationListItem, "id" | "created_at">[]; total: number }>("/consultations/assistant-selection", { params: { offset }, signal });
  if (!data || !Array.isArray(data.items) || data.items.length > 10 || !Number.isSafeInteger(data.total) || data.total < 0) throw new Error("Invalid assessment list");
  // Retain selection metadata only; no predictions are attached automatically.
  return { items: data.items.map(item => {
    if (!item || typeof item.id !== "string" || !/^[a-zA-Z0-9-]{1,80}$/.test(item.id) || typeof item.created_at !== "string"
      || item.created_at.length > 64 || !Number.isFinite(Date.parse(item.created_at))) throw new Error("Invalid assessment metadata");
    return { id: item.id, created_at: item.created_at };
  }), total: data.total };
}
export async function fetchAssistantAssessment(id: string, signal: AbortSignal) {
  const { data } = await api.get<AssessmentContext>(`/consultations/${encodeURIComponent(id)}/assistant-context`, { signal });
  return data;
}
