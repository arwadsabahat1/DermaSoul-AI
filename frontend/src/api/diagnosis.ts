import { api } from "./client";
import type { DiagnosisResponse } from "../types/models";

export interface AnalysisJob {
  id: string; status: "queued" | "processing" | "completed" | "failed";
  created_at: string; started_at: string | null; finished_at: string | null;
  attempts: number; consultation_id: string | null; error_message: string | null; worker_available: boolean;
}
export async function analyzeDiagnosis(formData: FormData, idempotencyKey: string): Promise<AnalysisJob> {
  const { data } = await api.post<AnalysisJob>("/diagnosis/analyze", formData, {
    headers: { "Idempotency-Key": idempotencyKey }, timeout: 60_000,
    maxContentLength: 25 * 1024 * 1024, maxBodyLength: 25 * 1024 * 1024,
  });
  return data;
}
export async function fetchAnalysisJobs(): Promise<{ items: AnalysisJob[] }> {
  return (await api.get("/diagnosis/jobs")).data;
}
export async function fetchAnalysisJob(id: string): Promise<AnalysisJob> {
  return (await api.get(`/diagnosis/jobs/${encodeURIComponent(id)}`)).data;
}
export async function fetchAnalysisResult(id: string): Promise<DiagnosisResponse> {
  return (await api.get(`/diagnosis/jobs/${encodeURIComponent(id)}/result`)).data;
}
