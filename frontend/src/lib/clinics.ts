import type { Clinic } from "../types/clinics";

/** Never turn workbook text into HTML or accept script/data URLs as navigation. */
export function clinicExternalUrl(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return undefined;
    if (!url.hostname.includes('.') || /^(localhost|127\.|0\.|10\.|192\.168\.|169\.254\.|\[)/i.test(url.hostname)) return undefined;
    return url.href;
  } catch { return undefined; }
}

export function clinicMapUrl(clinic: Clinic): string {
  const params = new URLSearchParams({ api: "1", query: `${clinic.name} ${clinic.address}` });
  if (clinic.placeId) params.set("query_place_id", clinic.placeId);
  return `https://www.google.com/maps/search/?${params}`;
}

export function clinicDirectionsUrl(clinic: Clinic, origin = "", mode = "driving"): string {
  const params = new URLSearchParams({ api: "1", destination: `${clinic.name} ${clinic.address}`, travelmode: ["driving", "walking", "transit"].includes(mode) ? mode : "driving" });
  if (clinic.placeId) params.set("destination_place_id", clinic.placeId);
  if (origin.trim()) params.set("origin", origin.trim().slice(0, 200));
  return `https://www.google.com/maps/dir/?${params}`;
}

/** Embed only Google Maps. Public links and website iframes cannot supply another origin. */
export function clinicMapEmbed(clinic: Clinic): string {
  if (clinic.mapEmbed) {
    try {
      const url = new URL(clinic.mapEmbed);
      if (url.origin === "https://www.google.com" && url.pathname === "/maps/embed" && url.searchParams.has("pb")) return url.href;
    } catch { /* Use the address search below. */ }
  }
  const params = new URLSearchParams({ q: `${clinic.name} ${clinic.address}`, output: "embed" });
  return `https://www.google.com/maps?${params}`;
}

export function clinicTelephone(value: string | null): string | undefined {
  // Return the first explicitly listed Pakistani number, never letters or URL syntax.
  const match = value?.match(/(?:\+92|0092|0)[\d ()-]{8,22}/);
  if (!match) return undefined;
  let digits = match[0].replace(/\D/g, "");
  if (digits.startsWith("0092")) digits = digits.slice(2);
  if (digits.startsWith("0")) digits = `92${digits.slice(1)}`;
  return /^92\d{9,11}$/.test(digits) ? `tel:+${digits}` : undefined;
}

export function clinicEmail(value: string | null): string | undefined {
  return value && /^[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}$/.test(value) ? `mailto:${value}` : undefined;
}

export function clinicReviewCount(clinic: Clinic): string {
  const rating = clinic.rating;
  return rating?.countLabel ?? (rating?.count != null ? rating.count.toLocaleString("en-US") : "Count unavailable");
}

/** A preview never changes the published aggregate or implies there are only five reviews. */
export function clinicReviewPreview(clinic: Clinic): Clinic["reviews"] {
  return clinic.reviews.slice(0, 5);
}

export type ClinicFilters = { search: string; city: string; category: string; sort: string };
export function filterClinics(rows: readonly Clinic[], filters: ClinicFilters): Clinic[] {
  const terms = filters.search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const result = rows.filter(c => (!filters.city || c.city === filters.city) && (!filters.category || c.category === filters.category) && terms.every(term => `${c.name} ${c.city} ${c.address} ${c.category} ${c.services} ${c.description}`.toLocaleLowerCase().includes(term)));
  return result.sort((a, b) => {
    if (filters.sort === "rating") return (b.rating?.value ?? -1) - (a.rating?.value ?? -1) || a.name.localeCompare(b.name);
    if (filters.sort === "reviews") return (b.rating?.count ?? -1) - (a.rating?.count ?? -1) || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  });
}
