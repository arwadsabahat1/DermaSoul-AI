import { test, expect, type Page } from "../../frontend/node_modules/@playwright/test/index.js";
import AxeBuilder from "../../frontend/node_modules/@axe-core/playwright/dist/index.js";

async function assessment(page: Page, overrides: Record<string, unknown> = {}) {
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) { await route.continue(); return; }
    if (path.startsWith("/api/education/")) {
      await route.fulfill({ status: 404, json: { detail: "Use the local educational library." } });
      return;
    }
    const responses: Record<string, unknown> = {
      "/api/auth/me": { id: "reference-patient", email: "synthetic@example.org", role: "user", is_active: true },
      "/api/auth/csrf": { csrf_token: "synthetic-reference-proof" },
      "/api/doctor-reviews/workspace": { doctor: null, unread_count: 0 },
      "/api/doctor-reviews/available": [],
      "/api/consultations/reference-test": {
        id: "reference-test", predicted_disease: "Eczema", disease_confidence: 0.7,
        disease_confidence_level: "Moderate", predicted_skin_type: "dry", skin_type_confidence: 0.7,
        skin_type_confidence_level: "Moderate", risk_level: "Low", created_at: "2026-12-08T08:00:00Z",
        symptoms: "Synthetic symptoms", doctor_warning: "Educational assessment only.",
        condition_explanation: "Saved explanation for this synthetic assessment.",
        retrieved_knowledge: ["Warts", " Eczema ", "Tinea", "warts", ""], ...overrides,
      },
    };
    await route.fulfill({ json: responses[path] ?? { items: [], total: 0 } });
  });
  await page.goto("/app/consultations/reference-test");
  await expect(page.getByRole("heading", { name: "Eczema", exact: true }).first()).toBeVisible();
}

test("saved references distinguish the primary prediction, collapse other matches and link to education", async ({ page }, info) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  await assessment(page);
  const section = page.getByRole("region", { name: "Reference information considered" });
  await expect(section.getByText("Main condition reference", { exact: true })).toBeVisible();
  await expect(section.getByText("Saved explanation for this synthetic assessment.", { exact: true })).toBeVisible();
  await expect(section.getByText(/These matches do not confirm a diagnosis/)).toBeVisible();
  const mainLink = section.getByRole("link", { name: "View reference information about Eczema", exact: true });
  await expect(mainLink).toHaveAttribute("href", "/conditions/eczema");
  await expect(section.getByRole("heading", { name: "Warts", exact: true })).toBeHidden();
  const toggle = section.locator("summary");
  await expect(toggle).toHaveText("Other information matches (2)");
  await toggle.focus(); await page.keyboard.press("Enter");
  await expect(section.getByRole("heading", { name: "Warts", exact: true })).toHaveCount(1);
  await expect(section.getByRole("heading", { name: "Warts", exact: true })).toBeVisible();
  await expect(section.getByRole("link", { name: "View reference information about Tinea", exact: true }))
    .toHaveAttribute("href", "/conditions/tinea");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  const accessibility = await new AxeBuilder({ page }).include("section[aria-labelledby]")
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations).toEqual([]);
  await section.screenshot({ path: info.outputPath("reference-card-mobile.png") });
  await mainLink.click();
  await expect(page).toHaveURL(/\/conditions\/eczema$/);
  await expect(page.getByRole("heading", { level: 1, name: /^Eczema(?:: educational overview)?$/ })).toBeVisible();
});

test("legacy and unknown references stay truthful and cannot inject markup or invent a main match", async ({ page }) => {
  const unknown = '<img src=x onerror="window.referenceInjection=true">';
  await assessment(page, { retrieved_knowledge: ["Warts", unknown] });
  const section = page.getByRole("region", { name: "Reference information considered" });
  await expect(section.getByText("Main condition reference", { exact: true })).toHaveCount(0);
  await section.locator("summary").click();
  await expect(section.getByRole("heading", { name: unknown, exact: true })).toBeVisible();
  await expect(section.getByText("No overview is available for this saved reference.", { exact: true })).toBeVisible();
  await expect(section.getByRole("link")).toHaveCount(1);
  await expect(section.locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).referenceInjection)).toBeUndefined();
  await assessment(page, { retrieved_knowledge: null });
  await expect(page.getByRole("region", { name: "Reference information considered" })).toHaveCount(0);
});
