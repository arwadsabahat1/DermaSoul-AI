import { api } from "./client";
import type { Dermatologist } from "../types/models";
import { catalogPage, type CatalogPage, type CatalogQuery } from "./catalog";

export async function fetchDermatologistPage(query: CatalogQuery, signal?: AbortSignal) {
  const { data } = await api.get<CatalogPage<Dermatologist> | Dermatologist[]>("/dermatologists", { params: { ...query, paged: true }, signal });
  return catalogPage(data, query);
}

export async function fetchAdminDermatologistPage(query: CatalogQuery, signal?: AbortSignal) {
  const { data } = await api.get<CatalogPage<Dermatologist> | Dermatologist[]>("/dermatologists/admin", { params: { ...query, paged: true }, signal });
  return catalogPage(data, query);
}

export async function fetchDermatologists(includeInactive = false) {
  const { data } = await api.get<Dermatologist[]>("/dermatologists", {
    params: { include_inactive: includeInactive || undefined },
  });
  return data;
}

export async function fetchAdminDermatologists() {
  const { data } = await api.get<Dermatologist[]>("/dermatologists/admin");
  return data;
}

export type DermatologistMutationInput = Omit<Dermatologist, "id" | "created_at" | "updated_at">;

export async function createDermatologist(payload: DermatologistMutationInput) {
  const { data } = await api.post<Dermatologist>("/dermatologists", payload);
  return data;
}

export async function updateDermatologist(id: string, payload: Partial<DermatologistMutationInput>) {
  const { data } = await api.put<Dermatologist>(`/dermatologists/${id}`, payload);
  return data;
}

export async function deleteDermatologist(id: string) {
  await api.delete(`/dermatologists/${id}`);
}
