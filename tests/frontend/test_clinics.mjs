import assert from "node:assert/strict";
import path from "node:path";
import fs from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const frontend = fileURLToPath(new URL("../../frontend/", import.meta.url));
const require = createRequire(path.join(frontend, "package.json"));
const { createServer } = await import(pathToFileURL(require.resolve("vite")));
const server = await createServer({ root: frontend, configFile: false, appType: "custom", server: { middlewareMode: true }, optimizeDeps: { noDiscovery: true } });
try {
  const { clinics } = await server.ssrLoadModule("/src/data/clinics.ts");
  const helpers = await server.ssrLoadModule("/src/lib/clinics.ts");
  const { securityHeaders } = await server.ssrLoadModule("/securityHeaders.ts");
  assert.equal(clinics.length, 60);
  assert.equal(new Set(clinics.map(c => c.id)).size, 60);
  for (const city of ["Islamabad", "Rawalpindi"]) assert.equal(clinics.filter(c => c.city === city).length, 30);
  const quotedWords = new Map();
  const summaryWords = new Map();
  for (const c of clinics) {
    assert.ok(c.name && c.address && c.description && c.sources.length);
    assert.ok(!("pricing" in c));
    for (const url of c.sources) assert.ok(helpers.clinicExternalUrl(url));
    if (c.rating) {
      assert.ok(c.rating.source && c.rating.provider);
      assert.ok(c.rating.value === null || (c.rating.value >= 0 && c.rating.value <= 5));
      assert.ok(c.rating.count === null || (Number.isInteger(c.rating.count) && c.rating.count >= 0));
    }
    assert.ok(c.photos.length <= 2);
    for (const photo of c.photos) {
      assert.match(photo.url, /^\/images\/clinics\/[A-Za-z0-9.-]+\.jpg$/);
      assert.ok(photo.url.startsWith(`/images/clinics/${c.id}-`), "A clinic must not receive another clinic’s asset");
      assert.ok(["photo", "portrait", "logo"].includes(photo.kind));
      assert.ok(photo.credit && photo.alt);
      if (photo.kind === "logo") assert.match(photo.credit, /logo|icon/i);
      await fs.access(path.join(frontend, "public", photo.url));
      assert.ok(photo.alt && helpers.clinicExternalUrl(photo.source));
    }
    for (const review of c.reviews) {
      assert.ok(review.author && review.excerpt && helpers.clinicExternalUrl(review.source));
      assert.ok(review.rating == null || (review.rating >= 0 && review.rating <= 5));
      const host = new URL(review.source).hostname;
      const budget = review.kind === "summary" ? summaryWords : quotedWords;
      budget.set(host, (budget.get(host) ?? 0) + review.excerpt.split(/\s+/).length);
    }
  }
  assert.ok([...quotedWords.values()].every(count => count <= 25));
  assert.ok([...summaryWords.values()].every(count => count <= 200));
  for (const bad of ["javascript:alert(1)","data:text/html,x","https://user:pass@example.com", "http://127.0.0.1/x","http://[::1]/", "not a url"]) assert.equal(helpers.clinicExternalUrl(bad), undefined);
  assert.equal(helpers.clinicTelephone("+92 330 9368682 (WhatsApp)"), "tel:+923309368682");
  assert.equal(helpers.clinicTelephone("0300 5018959"), "tel:+923005018959");
  assert.equal(helpers.clinicTelephone("javascript:123"), undefined);
  assert.equal(helpers.clinicEmail("x@example.org?body=oops"), undefined);
  assert.equal(helpers.clinicEmail("clinic@example.org"), "mailto:clinic@example.org");
  const clinic = clinics[0];
  const manyReviews = { ...clinic, reviews: Array.from({ length: 9 }, (_, index) => ({ excerpt: `Fixture ${index}`, author: `Person ${index}`, source: "https://example.org", date: null, label: "Test fixture" })) };
  assert.equal(helpers.clinicReviewPreview(manyReviews).length, 5);
  assert.equal(manyReviews.reviews.length, 9); // Preview does not mutate the source.
  assert.equal(helpers.clinicReviewPreview(manyReviews)[4].author, "Person 4");
  assert.equal(new URL(helpers.clinicMapUrl(clinic)).hostname, "www.google.com");
  const poisoned = { ...clinic, mapEmbed: "https://evil.example/maps/embed?pb=x" };
  assert.equal(new URL(helpers.clinicMapEmbed(poisoned)).origin, "https://www.google.com");
  const route = new URL(helpers.clinicDirectionsUrl(clinic, 'x&destination=evil#<script>', 'invalid'));
  assert.equal(route.searchParams.get("origin"), 'x&destination=evil#<script>');
  assert.equal(route.searchParams.get("destination"), `${clinic.name} ${clinic.address}`);
  assert.equal(route.searchParams.get("travelmode"), "driving");
  assert.equal(helpers.filterClinics(clinics, { city: "Rawalpindi", category: "", search: "Taskeen", sort: "name" }).length, 1);
  assert.equal(helpers.filterClinics(clinics, { city: "Islamabad", category: "", search: "Taskeen", sort: "name" }).length, 0);
  const ordered = helpers.filterClinics(clinics, { city: "", category: "", search: "", sort: "rating" });
  assert.equal(ordered.at(-1).rating?.value ?? null, null);
  assert.equal(clinics.find(c => c.id === "ISB-06").rating.count, null); // Rounded 1.3K is not invented as an exact 1,300.
  assert.equal(clinics.find(c => c.id === "ISB-21").reviews.length, 0); // Unrelated car-wash widget quarantined.
  assert.equal(clinics.find(c => c.id === "ISB-01").reviews.length, 0); // Unmatched brand-wide reviews excluded.
  assert.equal(clinics.find(c => c.id === "RWP-07").reviews.length, 0); // Ambiguous practitioner/clinic widget excluded.
  assert.equal(clinics.find(c => c.id === "ISB-22").photos.length, 0); // Branch-unconfirmed gallery excluded.
  assert.ok(clinics.find(c => c.id === "RWP-28").rating === null); // Other city's Skin O'Clock score excluded.
  const csp = securityHeaders()["Content-Security-Policy"];
  assert.ok(csp.includes("https://www.google.com/maps"));
  assert.ok(csp.includes("object-src 'none'") && csp.includes("frame-ancestors 'none'") && csp.includes("https://accounts.google.com/gsi/"));
  console.log("Clinic data, scope, provenance, filtering, link escaping, contact parsing, review quarantine and CSP checks passed.");
} finally { await server.close(); }
