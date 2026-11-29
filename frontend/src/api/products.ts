import { api } from "./client";
import type { Product } from "../types/models";
import { catalogPage, type CatalogPage, type CatalogQuery } from "./catalog";

export async function fetchProducts() {
  const { data } = await api.get<Product[]>("/products");
  return data;
}

export async function fetchProductPage(query: CatalogQuery, signal?: AbortSignal) {
  const { data } = await api.get<CatalogPage<Product> | Product[]>("/products", { params: { ...query, paged: true }, signal });
  return catalogPage(data, query);
}

export async function checkCatalogLabel(label: string, knownAllergies: string | null, signal?: AbortSignal) {
  const { data } = await api.post<{ warnings: { productName: string; note: string }[]; total: number }>(
    "/products/check-label", { label, known_allergies: knownAllergies }, { signal },
  );
  if (!Array.isArray(data.warnings) || !Number.isInteger(data.total)) throw new Error("Catalog cautions could not be checked.");
  return data;
}
