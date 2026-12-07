import { test, expect, type Page } from "../../frontend/node_modules/@playwright/test/index.js";

type Outcome = "requested" | "confirmed" | "expired" | "not_attended" | "completed";
async function appointments(page: Page, initial: Outcome, patient = false, future = false) {
  let status = initial;
  const changes: { status: string; note: string }[] = [];
  const stamp = new Date(Date.now() + (future ? 86_400_000 : -86_400_000));
  const row = () => ({ id: "test-appointment", review_id: "test-case", status,
    doctor_name: "Dr Synthetic", patient_name: "Synthetic Patient", patient_note: "", doctor_note: "",
    is_patient: patient, case_shared: true, created_at: stamp.toISOString(), updated_at: stamp.toISOString(),
    slot: { id: "test-slot", dermatologist_id: "test-doctor", starts_at: stamp.toISOString(),
      ends_at: new Date(stamp.getTime() + 1_800_000).toISOString(), mode: "video", location: "", is_active: true } });
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    // Vite serves source modules under /src/api/; those are not HTTP API calls.
    if (!path.startsWith("/api/")) { await route.continue(); return; }
    if (path.endsWith("/appointments/test-appointment/status")) {
      const body = route.request().postDataJSON(); changes.push(body); status = body.status;
      await route.fulfill({ json: row() }); return;
    }
    const responses: Record<string, unknown> = {
      "/api/auth/me": { id: patient ? "test-patient" : "test-doctor", email: "synthetic@example.org", role: "user", is_active: true, email_verified: true, email_verification_required: false },
      "/api/auth/csrf": { csrf_token: "isolated-appointment-test" },
      "/api/auth/options": { google_client_id: null },
      "/api/doctor-reviews/workspace": { doctor: patient ? null : { id: "test-doctor", doctor_name: "Dr Synthetic", is_active: true }, unread_count: 0 },
      "/api/doctor-reviews/appointments": { total: 1, items: [row()] },
      "/api/doctor-reviews/slots/mine": { total: 0, items: [] },
    };
    await route.fulfill({ json: responses[path] ?? { total: 0, items: [] } });
  });
  await page.goto("/app/appointments" + (patient ? "" : "?doctor=1"));
  await expect(page.getByText(patient ? "Dr Synthetic" : "Synthetic Patient", { exact: true })).toBeVisible();
  return changes;
}

test("doctor can expire a past unconfirmed request, retaining its card", async ({ page }) => {
  const changes = await appointments(page, "requested");
  await expect(page.getByRole("button", { name: "Confirm appointment", exact: true })).toHaveCount(0);
  page.once("dialog", dialog => dialog.dismiss());
  await page.getByRole("button", { name: "Mark expired", exact: true }).click();
  expect(changes).toHaveLength(0);
  await page.getByRole("textbox", { name: "Note to patient", exact: false }).fill("The time passed without confirmation.");
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Mark expired", exact: true }).click();
  await expect.poll(() => changes).toEqual([{ status: "expired", note: "The time passed without confirmation." }]);
  await expect(page.getByText(/^expired$/i)).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark expired", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Open shared case" })).toBeVisible();
});

test("doctor can record not attended for a past confirmed visit", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const changes = await appointments(page, "confirmed");
  await expect(page.getByRole("button", { name: "Mark completed", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark expired", exact: true })).toHaveCount(0);
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Mark not attended", exact: true }).click();
  await expect.poll(() => changes[0]?.status).toBe("not_attended");
  await expect(page.getByText(/^not attended$/i)).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark completed", exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
});

test("patient can view past outcomes without doctor controls", async ({ page }) => {
  await appointments(page, "not_attended", true);
  await expect(page.getByText(/^not attended$/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Mark / })).toHaveCount(0);
});

test("future appointment controls remain available without past-outcome controls", async ({ page }) => {
  await appointments(page, "requested", false, true);
  await expect(page.getByRole("button", { name: "Confirm appointment", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Decline appointment", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel appointment", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Mark / })).toHaveCount(0);
});
