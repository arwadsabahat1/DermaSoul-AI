import { test, expect, type Page } from "../../frontend/node_modules/@playwright/test/index.js";
import fs from "node:fs/promises";
const password = "IsolatedTest123!";

test("new password account verifies email before login; email scanners cannot consume the link", async ({ page }) => {
  const email = "verification-browser@example.org";
  await page.goto("/register");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password (8+ chars)", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page).toHaveURL(/\/verify-email$/);
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  const captured = await (await page.request.get("http://127.0.0.1:8011/test/verification-link", {
    params: { email }, headers: { "X-Verification-Key": "isolated-browser-controls" },
  })).json();
  expect(captured.link).toContain("/verify-email#token=");
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in securely" }).click();
  await expect(page).toHaveURL(/\/verify-email$/);
  const link = new URL(captured.link);
  await page.goto(link.pathname + link.hash);
  await expect(page.getByRole("heading", { name: "Confirm your email" })).toBeVisible();
  await expect(page).toHaveURL(/\/verify-email$/);
  // Loading the page does not confirm. The deliberate button click consumes it.
  await page.getByRole("button", { name: "Verify email", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
  await page.getByRole("main").getByRole("link", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in securely" }).click();
  await expect(page).toHaveURL(/\/app\/dashboard$/);
  await expect(page.getByRole("link", { name: "Verify email", exact: true })).toHaveCount(0);
  await page.goto(link.pathname + link.hash);
  await page.getByRole("button", { name: "Verify email", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(1);
  await expect(page.getByRole("alert")).toContainText("invalid or has expired");
});

async function login(page: Page, name = "patient") {
  await page.goto("/login");
  await page.locator('input[type="email"]').fill(name + "@example.org");
  await page.locator('input[type="password"]').fill(password);
  await page.getByRole("button", { name: "Sign in securely" }).click();
  await expect(page).toHaveURL(/\/app\//);
}
async function mutate(page: Page, endpoint: string, data: object) {
  const csrf = await (await page.request.get("/api/auth/csrf")).json();
  const response = await page.request.post("/api" + endpoint, { headers: { "X-CSRF-Token": csrf.csrf_token }, data });
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.json();
}

test("cookie login survives reload, rejects forged mutations, and logout revokes the session", async ({ page, context }) => {
  await login(page);
  await page.reload(); await expect(page.getByRole("heading", { name: "My dashboard" })).toBeVisible();
  const cookie = (await context.cookies()).find(item => item.name === "dermasoul_session");
  expect(cookie?.httpOnly).toBe(true); expect(cookie?.sameSite).toBe("Lax");
  expect(await page.evaluate(() => document.cookie.includes("dermasoul_session") || localStorage.getItem("dermasoul_token") !== null)).toBe(false);
  expect((await page.request.post("/api/auth/sessions/revoke-others")).status()).toBe(403);
  await page.goto("/app/profile"); await expect(page.getByRole("heading", { name: "Signed-in devices" })).toBeVisible();
  await page.getByRole("button", { name: "Log out", exact: true }).filter({ visible: true }).first().click();
  await expect(page).not.toHaveURL(/\/app\//);
  expect((await page.request.get("/api/auth/me", { headers: { Authorization: "Bearer " + cookie!.value } })).status()).toBe(401);
});

test("queued analysis survives leaving and reloading, replay does not duplicate it, and worker publishes one result", async ({ page }) => {
  await login(page);
  const health = await (await page.request.get("http://127.0.0.1:8011/test/health")).json();
  expect(health.isolated).toBe(true);
  await page.request.post("http://127.0.0.1:8011/test/worker/stop", { headers: { "X-Verification-Key": "isolated-browser-controls" } });
  await page.goto("/app/analyze");
  const photo = await fs.readFile(health.test_root + "/uploads/sample.png");
  await page.locator('input[type="file"]').first().setInputFiles({ name: "sample.png", mimeType: "image/png", buffer: photo });
  await page.locator("textarea").first().fill("Synthetic itchy dry rash");
  const submission = page.waitForResponse(response => response.url().endsWith("/api/diagnosis/analyze") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Analyze skin", exact: true }).click();
  const response = await submission; expect(response.status()).toBe(202);
  const job = await response.json(); const key = response.request().headers()["idempotency-key"];
  await expect(page.getByRole("heading", { name: "Analysis: Queued" })).toBeVisible();
  const csrf = await (await page.request.get("/api/auth/csrf")).json();
  const replay = await page.request.post("/api/diagnosis/analyze", { headers: { "X-CSRF-Token": csrf.csrf_token, "Idempotency-Key": key },
    multipart: { symptoms: "Synthetic itchy dry rash", image: { name: "sample.png", mimeType: "image/png", buffer: photo } } });
  expect(replay.status()).toBe(202); expect((await replay.json()).id).toBe(job.id);
  await page.goto("/app/dashboard"); await page.getByRole("link", { name: "View progress", exact: true }).first().click();
  await page.reload(); await expect(page.getByRole("heading", { name: "Analysis: Queued" })).toBeVisible();
  let interruptedResult = false;
  await page.route("**/api/diagnosis/jobs/*/result", async route => {
    if (!interruptedResult) { interruptedResult = true; await route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Temporarily unavailable"}' }); }
    else await route.continue();
  });
  await page.request.post("http://127.0.0.1:8011/test/worker/start", { headers: { "X-Verification-Key": "isolated-browser-controls" } });
  await expect(page.getByRole("heading", { name: "Analysis: Completed" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Synthetic assessment for testing.", { exact: true })).toBeAttached();
  expect(interruptedResult).toBe(true);
  const jobs = await (await page.request.get("/api/diagnosis/jobs")).json();
  expect(jobs.items).toHaveLength(1);
  await page.getByRole("link", { name: "Open saved assessment", exact: true }).click();
  const image = await page.request.get(`/api/consultations/${jobs.items[0].consultation_id}/image`);
  expect(image.status()).toBe(200); expect(image.headers()["cache-control"]).toContain("no-store");
  const pdf = await page.request.get(`/api/consultations/${jobs.items[0].consultation_id}/download-pdf`);
  expect(pdf.status()).toBe(200); expect((await pdf.body()).subarray(0, 4).toString()).toBe("%PDF");
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto("/app/analyze?job=" + job.id);
  await expect(page.getByRole("heading", { name: "Analysis: Completed" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("patient sharing, doctor feedback and patient timeline retain their access boundaries", async ({ page, browser }) => {
  await login(page);
  const review = await mutate(page, "/doctor-reviews/cases", { consultation_id: "saved-assessment", dermatologist_id: "doctor-profile", patient_message: "Please review this synthetic assessment.", consent: true });
  const doctorContext = await browser.newContext({ baseURL: "http://127.0.0.1:5175" });
  const doctor = await doctorContext.newPage();
  try {
    await login(doctor, "doctor"); await doctor.goto("/app/reviews/" + review.id);
    await doctor.getByRole("button", { name: "Accept request", exact: true }).click();
    await doctor.getByRole("button", { name: "Start review", exact: true }).click();
    await doctor.getByLabel("Your assessment", { exact: true }).fill("Synthetic doctor assessment: arrange an in-person examination.");
    await doctor.getByLabel("Advice", { exact: true }).fill("Bring your current skincare products to your appointment.");
    await doctor.getByLabel("Follow-up instructions", { exact: true }).fill("Contact the clinic for follow-up.");
    await doctor.getByRole("button", { name: "Publish review to patient", exact: true }).click();
    await expect(doctor.getByText("Synthetic doctor assessment: arrange an in-person examination.", { exact: true })).toBeVisible();
    await page.goto("/app/reviews/" + review.id);
    await expect(page.getByRole("heading", { name: "Case timeline", exact: true })).toBeVisible();
    await expect(page.getByText("Synthetic doctor assessment: arrange an in-person examination.", { exact: true })).toBeVisible();
    const otherContext = await browser.newContext({ baseURL: "http://127.0.0.1:5175" });
    try {
      const other = await otherContext.newPage(); await login(other, "other");
      expect((await other.request.get("/api/doctor-reviews/cases/" + review.id)).status()).toBe(404);
    } finally { await otherContext.close(); }
  } finally { await doctorContext.close(); }
});
