import {
  test,
  expect,
  type Page,
  type Route,
} from "../../frontend/node_modules/@playwright/test/index.js";
import AxeBuilder from "../../frontend/node_modules/@axe-core/playwright/dist/index.js";
import fs from "node:fs/promises";
import path from "node:path";

const user = {
  id: "synthetic-admin",
  email: "synthetic@example.org",
  role: "admin",
  is_active: true,
  email_verified: true,
  email_verification_required: false,
};
const profile = {
  revision: "a".repeat(64),
  id: "synthetic-profile",
  user_id: user.id,
  full_name: "Synthetic Patient",
  known_allergies: "nickel",
  age: 25,
};
const summary = (id: string, name: string) => ({
  id,
  predicted_disease: name,
  risk_level: "Low",
  predicted_skin_type: "Dry",
  disease_confidence: 0.7,
  skin_type_confidence: 0.7,
  created_at: "2026-11-27T09:00:00Z",
});
type Handler = (route: Route, path: string) => Promise<boolean | void>;
async function mockApi(page: Page, custom?: Handler, authenticated = true) {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (await custom?.(route, path)) return;
    if (path === "/api/auth/me" && !authenticated) {
      await route.fulfill({
        status: 401,
        json: { detail: "Synthetic signed out" },
      });
      return;
    }
    if (path.startsWith("/api/education/")) {
      await route.fulfill({
        status: 404,
        json: { detail: "Synthetic canonical fallback" },
      });
      return;
    }
    const responses: Record<string, unknown> = {
      "/api/auth/me": user,
      "/api/auth/options": { google_client_id: null },
      "/api/auth/csrf": { csrf_token: "synthetic-csrf" },
      "/api/auth/login": { csrf_token: "synthetic-csrf" },
      "/api/auth/logout": {},
      "/api/profile/me": profile,
      "/api/auth/sessions": [],
      "/api/products": [],
      "/api/products/check-label": { warnings: [], total: 0 },
      "/api/education": [],
      "/api/dermatologists": [],
      "/api/dermatologists/admin": [],
      "/api/admin/users": [],
      "/api/admin/consultations/flagged": [],
      "/api/admin/stats": {
        total_users: 2,
        active_users: 2,
        disabled_users: 0,
        total_consultations: 1,
        high_risk_consultations: 0,
        consultations_by_risk: { Low: 1 },
      },
      "/api/doctor-reviews/admin/access": [],
      "/api/doctor-reviews/available": [],
      "/api/doctor-reviews/workspace": { doctor: null, unread_count: 0 },
      "/api/doctor-reviews/patient-dashboard": {
        unanswered_questions: 0,
        new_feedback: 0,
        active_review_count: 0,
        attention: [],
        active_reviews: [],
        next_appointment: null,
      },
      "/api/consultations": { items: [], total: 0 },
      "/api/diagnosis/jobs": { items: [] },
    };
    await route.fulfill({ json: responses[path] ?? { items: [], total: 0 } });
  });
}
function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
async function settleResponse(page: Page) {
  await page.evaluate(
    () =>
      new Promise<void>((done) =>
        requestAnimationFrame(() => requestAnimationFrame(() => done())),
      ),
  );
}

test("password recovery announces each error and success once", async ({ page }) => {
  let fail = true;
  await mockApi(page, async (route, path) => {
    if (path === "/api/auth/options") {
      await route.fulfill({ json: { google_client_id: null, password_reset_enabled: true } });
      return true;
    }
    if (path === "/api/auth/forgot-password" || path === "/api/auth/reset-password") {
      await route.fulfill(fail
        ? { status: 400, json: { detail: "Synthetic recovery error. Please try again." } }
        : { json: { message: "A synthetic reset link has been requested." } });
      return true;
    }
  }, false);
  await page.goto("/forgot-password");
  await page.getByLabel("Email", { exact: true }).fill("synthetic@example.org");
  await page.getByRole("button", { name: "Send reset link", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(1);
  await expect(page.getByRole("alert")).toContainText("Synthetic recovery error");
  fail = false;
  await page.getByRole("button", { name: "Send reset link", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "A synthetic reset link" })).toHaveCount(1);
  await expect(page.getByRole("alert")).toHaveCount(0);

  fail = true;
  await page.goto("/reset-password#token=synthetic-test-only-token");
  await page.getByLabel("New password", { exact: true }).fill("SyntheticReset123!");
  await page.getByLabel("Confirm new password", { exact: true }).fill("SyntheticReset123!");
  await page.getByRole("button", { name: "Reset password", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(1);
  await expect(page.getByRole("alert")).toContainText("Synthetic recovery error");
  fail = false;
  await page.getByRole("button", { name: "Reset password", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Password updated", exact: true })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Your password has been reset successfully" })).toHaveCount(1);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("switching admin patients cannot mix their histories", async ({
  page,
}) => {
  const first = deferred(),
    started = deferred(),
    completed = deferred();
  await mockApi(page, async (route, path) => {
    if (path === "/api/admin/users") {
      await route.fulfill({
        json: ["a", "b"].map((id) => ({
          ...user,
          id,
          email: `patient-${id}@example.org`,
          created_at: "2026-11-01T00:00:00Z",
        })),
      });
      return true;
    }
    if (path === "/api/admin/users/a/consultations") {
      started.resolve();
      await first.promise;
      await route
        .fulfill({
          json: { total: 1, items: [summary("a", "Patient A condition")] },
        })
        .catch(() => {});
      completed.resolve();
      return true;
    }
    if (path === "/api/admin/users/b/consultations") {
      await route.fulfill({
        json: { total: 1, items: [summary("b", "Patient B condition")] },
      });
      return true;
    }
  });
  await page.goto("/app/admin/users");
  await page
    .getByRole("button", { name: "View history", exact: true })
    .nth(0)
    .click();
  await started.promise;
  await page
    .getByRole("button", { name: "View history", exact: true })
    .nth(1)
    .click();
  await expect(
    page.getByText("Patient B condition", { exact: true }),
  ).toBeVisible();
  first.resolve();
  await completed.promise;
  await settleResponse(page);
  await expect(
    page.getByText("Patient A condition", { exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByText("Patient B condition", { exact: true }),
  ).toBeVisible();
});

test("article editor ignores obsolete loads and only saves the selected article", async ({
  page,
}) => {
  const first = deferred(),
    started = deferred(),
    completed = deferred();
  let saved: { path: string; title: string } | null = null;
  const a = {
    id: "a",
    slug: "synthetic-a",
    title: "Synthetic Article A",
    category: "Synthetic",
    content: "Synthetic article A content long enough for validation.",
  };
  const b = {
    ...a,
    id: "b",
    slug: "synthetic-b",
    title: "Synthetic Article B",
  };
  await mockApi(page, async (route, path) => {
    if (path === "/api/education") {
      await route.fulfill({ json: [a, b] });
      return true;
    }
    if (path === "/api/education/synthetic-a") {
      started.resolve();
      await first.promise;
      await route.fulfill({ json: a }).catch(() => {});
      completed.resolve();
      return true;
    }
    if (path === "/api/education/synthetic-b") {
      if (route.request().method() === "PUT")
        saved = { path, title: route.request().postDataJSON().title };
      await route.fulfill({ json: b });
      return true;
    }
  });
  await page.goto("/app/admin/education");
  await page.getByRole("button", { name: "Edit", exact: true }).nth(0).click();
  await started.promise;
  await expect(
    page.getByRole("button", { name: "Update article", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Edit", exact: true }).nth(1).click();
  await expect(page.getByLabel(/^Title/)).toHaveValue(b.title);
  first.resolve();
  await completed.promise;
  await settleResponse(page);
  await expect(page.getByLabel(/^Title/)).toHaveValue(b.title);
  await page
    .getByRole("button", { name: "Update article", exact: true })
    .click();
  await expect
    .poll(() => saved)
    .toEqual({ path: "/api/education/synthetic-b", title: b.title });
});

test("an expired startup response cannot sign out a fresh login", async ({
  page,
}) => {
  const old = deferred(),
    started = deferred();
  let initial = true;
  await mockApi(page, async (route, path) => {
    if (path === "/api/auth/me" && initial) {
      initial = false;
      started.resolve();
      await old.promise;
      await route.fulfill({
        status: 401,
        json: { detail: "Old synthetic session" },
      });
      return true;
    }
  });
  await page.goto("/login");
  await started.promise;
  await page.getByLabel("Email", { exact: true }).fill("synthetic@example.org");
  await page.getByLabel("Password", { exact: true }).fill("Synthetic123!");
  await page.getByRole("button", { name: "Sign in securely" }).click();
  await expect(page).toHaveURL(/\/app\/dashboard$/);
  const oldResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/auth/me") && response.status() === 401,
  );
  old.resolve();
  await (await oldResponse).finished();
  await settleResponse(page);
  await expect(
    page.getByRole("heading", { name: "My dashboard" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/app\/dashboard$/);
});

test("anonymous startup does not cancel concurrent Google options loading", async ({
  page,
}) => {
  const check = deferred(),
    options = deferred(),
    optionsStarted = deferred();
  await mockApi(page, async (route, path) => {
    if (path === "/api/auth/me") {
      await check.promise;
      await route.fulfill({
        status: 401,
        json: { detail: "Synthetic anonymous startup" },
      });
      return true;
    }
    if (path === "/api/auth/options") {
      optionsStarted.resolve();
      await options.promise;
      await route.fulfill({ json: { google_client_id: null } });
      return true;
    }
  });
  await page.goto("/login");
  await optionsStarted.promise;
  const checked = page.waitForResponse((response) =>
    response.url().endsWith("/api/auth/me"),
  );
  check.resolve();
  await (await checked).finished();
  await settleResponse(page);
  options.resolve();
  await expect(
    page.getByText("Google sign-in is not available yet.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Try Google again" }),
  ).toHaveCount(0);
});

test("cross-tab session changes immediately hide private content", async ({
  page,
  context,
}) => {
  const refresh = deferred(),
    started = deferred();
  let delay = false;
  await context.route("**/api/auth/me", async (route) => {
    if (delay) {
      started.resolve();
      await refresh.promise;
      await route.fulfill({
        status: 401,
        json: { detail: "Synthetic signed out" },
      });
    } else await route.fulfill({ json: user });
  });
  await mockApi(page, async (route, path) => {
    if (path === "/api/auth/me") {
      await route.fallback();
      return true;
    }
  });
  await page.goto("/app/profile");
  await expect(page.getByLabel("Full name", { exact: true })).toHaveValue(
    profile.full_name,
  );
  delay = true;
  const sender = await context.newPage();
  await sender.goto("/");
  await sender.evaluate(() => {
    const channel = new BroadcastChannel("dermasoul-auth");
    channel.postMessage("changed");
    setTimeout(() => channel.close(), 1000);
  });
  await started.promise;
  await expect(page.getByLabel("Full name", { exact: true })).toHaveCount(0);
  refresh.resolve();
  await expect(page).toHaveURL(/\/login$/);
  await sender.close();
});

test("profile failures can be retried and dirty forms protect navigation", async ({
  page,
}) => {
  let unavailable = true;
  await mockApi(page, async (route, path) => {
    if (path === "/api/profile/me") {
      await route.fulfill(
        unavailable
          ? { status: 503, json: { detail: "Synthetic profile unavailable" } }
          : {
              json: {
                ...profile,
                ...(route.request().method() === "PUT"
                  ? route.request().postDataJSON()
                  : {}),
              },
            },
      );
      return true;
    }
  });
  await page.goto("/app/profile");
  await expect(page.getByText("Loading your profile")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  unavailable = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await page
    .getByLabel("Full name", { exact: true })
    .fill("Unsaved synthetic edit");
  page.once("dialog", (dialog) => dialog.dismiss());
  await page
    .locator(".ds-sidebar")
    .getByRole("link", { name: "Dashboard", exact: true })
    .click();
  await expect(page).toHaveURL(/\/app\/profile$/);
  await expect(page.getByLabel("Full name", { exact: true })).toHaveValue(
    "Unsaved synthetic edit",
  );
  await page.getByRole("button", { name: "Save profile", exact: true }).click();
  await expect(
    page.getByText("Profile updated.", { exact: true }),
  ).toBeVisible();
  await page
    .locator(".ds-sidebar")
    .getByRole("link", { name: "Dashboard", exact: true })
    .click();
  await expect(page).toHaveURL(/\/app\/dashboard$/);
});

test("allergy-profile failures never masquerade as a complete personalized scan", async ({
  page,
}) => {
  await mockApi(page, async (route, path) => {
    if (path === "/api/profile/me") {
      await route.fulfill({
        status: 503,
        json: { detail: "Synthetic unavailable" },
      });
      return true;
    }
  });
  await page.goto("/app/products");
  await page
    .getByLabel("Ingredients from the product packaging")
    .fill("Water, nickel");
  await page.getByRole("button", { name: "Scan label", exact: true }).click();
  await expect(
    page.getByText(/saved allergies were not checked/i),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry allergy profile" }),
  ).toBeVisible();
  await expect(page.getByText("Add known allergies in")).toHaveCount(0);
});

test("large histories keep both ends reachable without eagerly fetching every photo", async ({
  page,
}) => {
  let photos = 0;
  await mockApi(page, async (route, path) => {
    if (path === "/api/consultations") {
      await route.fulfill({
        json: {
          total: 30,
          items: Array.from({ length: 30 }, (_, i) =>
            summary(`history-${i}`, `Synthetic condition ${i}`),
          ),
        },
      });
      return true;
    }
    if (/\/consultations\/history-\d+\/image/.test(path)) {
      photos++;
      expect(new URL(route.request().url()).searchParams.get("thumbnail")).toBe(
        "true",
      );
      await route.fulfill({
        status: 404,
        json: { detail: "Synthetic image unavailable" },
      });
      return true;
    }
  });
  await page.goto("/app/consultations");
  const timeline = page.getByRole("list", { name: "Assessment timeline" });
  await expect(
    timeline.getByText("Synthetic condition 0", { exact: true }),
  ).toBeInViewport();
  await expect.poll(() => photos).toBeGreaterThan(0);
  expect(photos).toBeLessThan(15);
  await timeline.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
  });
  await expect(
    timeline.getByText("Synthetic condition 29", { exact: true }),
  ).toBeInViewport();
});

test("analysis fits narrow columns and rejects unsupported files before uploading", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/app/analyze");
  await page
    .getByRole("heading", { name: "Skin condition analysis", exact: true })
    .waitFor();
  for (const width of [320, 390, 768, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    await expect
      .poll(() =>
        page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      )
      .toBe(true);
  }
  await page
    .locator("input[type=file]")
    .first()
    .setInputFiles({
      name: "invalid.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Synthetic invalid image"),
    });
  await expect(
    page.getByText("Choose a JPG or PNG image.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByAltText("Selected skin photograph preview"),
  ).toHaveCount(0);
});

test("notifications refresh automatically without a manual reload", async ({
  page,
}) => {
  let items: object[] = [];
  await page.clock.install();
  await mockApi(page, async (route, path) => {
    if (path === "/api/doctor-reviews/notifications") {
      await route.fulfill({ json: { total: items.length, items } });
      return true;
    }
  });
  await page.goto("/app/notifications");
  await expect(page.getByText("No review notifications yet.")).toBeVisible();
  items = [
    {
      id: "synthetic-update",
      review_id: "synthetic-case",
      message: "Synthetic new response",
      created_at: "2026-11-27T09:00:00Z",
      read_at: null,
      email_status: "disabled",
      target_path: "/app/reviews/synthetic-case",
    },
  ];
  await page.clock.runFor(31_000);
  await expect(page.getByText(/Synthetic new response/)).toBeVisible();
});

test("reduced-motion pages skip Three.js and enforce browser security headers", async ({
  page,
}) => {
  const modules: string[] = [];
  await mockApi(page, undefined, false);
  page.on("request", (request) => {
    if (request.url().includes("three.module")) modules.push(request.url());
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const response = await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator(".ds-sculpture-fallback")).toBeVisible();
  expect(modules).toEqual([]);
  await page.waitForLoadState("networkidle");
  expect(modules).toEqual([]);
  const headers = response!.headers();
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["content-security-policy"]).toContain(
    "frame-ancestors 'none'",
  );
  expect(headers["content-security-policy"]).not.toContain("'unsafe-eval'");
});

test("page navigation updates focus and titles without placing patient names in the title", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/app/dashboard");
  await page
    .locator(".ds-sidebar")
    .getByRole("link", { name: "My profile", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "My profile", exact: true }),
  ).toBeFocused();
  await expect(page).toHaveTitle("My profile | DermaSoul");
});

test("thumbnail responses preserve patient authorization and private cache headers", async ({
  page,
  browser,
}) => {
  async function login(request: Page["request"], account: string) {
    const { csrf_token } = await (await request.get("/api/auth/csrf")).json();
    const result = await request.post("/api/auth/login", {
      data: { email: `${account}@example.org`, password: "IsolatedTest123!" },
      headers: { "X-CSRF-Token": csrf_token },
    });
    expect(result.status(), await result.text()).toBe(200);
  }
  await login(page.request, "patient");
  const thumbnail = await page.request.get(
    "/api/consultations/saved-assessment/image?thumbnail=true",
  );
  expect(thumbnail.status()).toBe(200);
  expect(thumbnail.headers()["content-type"]).toContain("image/jpeg");
  expect(thumbnail.headers()["cache-control"]).toContain("private, no-store");
  expect(thumbnail.headers()["x-content-type-options"]).toBe("nosniff");
  expect((await thumbnail.body()).subarray(0, 2).toString("hex")).toBe("ffd8");
  const other = await browser.newContext({ baseURL: "http://127.0.0.1:5175" });
  try {
    expect(
      (
        await other.request.get(
          "/api/consultations/saved-assessment/image?thumbnail=true",
        )
      ).status(),
    ).toBe(401);
    await login(other.request, "other");
    expect(
      (
        await other.request.get(
          "/api/consultations/saved-assessment/image?thumbnail=true",
        )
      ).status(),
    ).toBe(404);
  } finally {
    await other.close();
  }
});

test("visual enhancements preserve form drafts across resizing and motion preference changes", async ({
  page,
}) => {
  await mockApi(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/app/profile");
  const name = page.getByLabel("Full name", { exact: true });
  await name.fill("Synthetic unsaved name");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(name).toHaveValue("Synthetic unsaved name");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settleResponse(page);
  await expect(name).toHaveValue("Synthetic unsaved name");
  await expect(async () => {
    const movingCards = await page.evaluate(
      () =>
        document.getAnimations().filter((animation) => {
          const target = (animation.effect as KeyframeEffect | null)?.target;
          return (
            animation.playState === "running" &&
            target instanceof Element &&
            Boolean(target.closest(".ds-card"))
          );
        }).length,
    );
    if (movingCards)
      console.log(
        "Remaining card animations",
        await page.evaluate(() =>
          document
            .getAnimations()
            .filter((animation) => {
              const target = (animation.effect as KeyframeEffect | null)
                ?.target;
              return (
                animation.playState === "running" &&
                target instanceof Element &&
                Boolean(target.closest(".ds-card"))
              );
            })
            .map((animation) => ({
              type: animation.constructor.name,
              timing: animation.effect?.getTiming(),
              frames: (animation.effect as KeyframeEffect)
                .getKeyframes()
                .map((frame) => Object.keys(frame)),
              rate: animation.playbackRate,
              currentTime: animation.currentTime,
            })),
        ),
      );
    expect(movingCards).toBe(0);
  }).toPass({ timeout: 2000 });
  await page.emulateMedia({ forcedColors: "active" });
  await settleResponse(page);
  await expect(name).toHaveValue("Synthetic unsaved name");
  await expect(
    page.getByRole("button", { name: "Save profile" }),
  ).toBeVisible();
  const selected = page
    .getByRole("navigation", { name: "Quick navigation" })
    .getByRole("link", { name: "Profile", exact: true });
  await expect(selected).toHaveAttribute("href", "/app/profile");
  const colors = await selected.evaluate((element) => {
    const probe = document.createElement("span");
    probe.style.color = "HighlightText";
    document.body.append(probe);
    const expected = getComputedStyle(probe).color;
    probe.remove();
    return { actual: getComputedStyle(element).color, expected };
  });
  expect(colors.actual).toBe(colors.expected);
});

test("public, patient, doctor and admin screens meet automated accessibility checks", async ({
  page,
}, testInfo) => {
  test.setTimeout(600_000);
  await mockApi(page, undefined, false);
  await page.emulateMedia({ reducedMotion: "reduce" });
  async function check(url: string) {
    console.log(`Reviewing ${url}`);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(url);
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    await page.evaluate(() => document.fonts.ready);
    await page.waitForLoadState("networkidle");
    const result = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .analyze();
    if (result.violations.length)
      await testInfo.attach(
        "accessibility-" + url.replaceAll("/", "-") + ".json",
        {
          body: JSON.stringify(result.violations, null, 2),
          contentType: "application/json",
        },
      );
    expect
      .soft(
        result.violations.map((item) => ({
          id: item.id,
          nodes: item.nodes.map((node) => ({
            target: node.target,
            summary: node.failureSummary,
          })),
        })),
        url,
      )
      .toEqual([]);
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: 1000 });
      // Chrome can acknowledge a viewport change before rendering the new layout.
      await page.evaluate(() => new Promise<void>(resolve => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }));
      await expect(async () => {
        const size = await page.evaluate(() => ({
          viewport: innerWidth,
          content: document.documentElement.scrollWidth,
        }));
        expect(size.content, `${url} at ${width}px`).toBeLessThanOrEqual(
          size.viewport,
        );
      }).toPass({ timeout: 5000 });
      if (process.env.DERMASOUL_CAPTURE_DIR && width !== 320) {
        await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR, { recursive: true });
        await page.screenshot({
          path: path.join(
            process.env.DERMASOUL_CAPTURE_DIR,
            `${doctorViewForCapture ? "doctor-" : ""}${url.replaceAll(/[^a-z0-9]/gi, "-")}-${width}.png`,
          ),
          fullPage: false,
        });
      }
    }
  }
  let doctorViewForCapture = false;
  for (const url of [
    "/",
    "/about",
    "/conditions",
    "/conditions/eczema",
    "/login",
    "/register",
    "/forgot-password",
    "/reset-password",
    "/verify-email",
  ])
    await check(url);
  let doctorView = false;
  await mockApi(page, async (route, path) => {
    if (path === "/api/doctor-reviews/workspace") {
      await route.fulfill({
        json: {
          doctor: doctorView
            ? {
                doctor_name: "Dr Synthetic",
                id: "doctor-access",
                is_active: true,
                available: true,
              }
            : null,
          unread_count: 0,
        },
      });
      return true;
    }
    if (path === "/api/doctor-reviews/cases/synthetic-case") {
      await route.fulfill({
        json: {
          id: "synthetic-case",
          consultation_id: "synthetic-assessment",
          dermatologist_id: "doctor-profile",
          doctor_name: "Dr Synthetic",
          patient_name: "Synthetic Patient",
          patient_message: "Synthetic question for review",
          status: "in_review",
          is_patient: !doctorView,
          doctor_available: true,
          has_image: false,
          consented_at: "2026-11-27T09:00:00Z",
          reviewed_at: null,
          assessment: null,
          consultation: {
            ...summary("synthetic-assessment", "Synthetic condition"),
            symptoms: "Synthetic symptoms",
            doctor_warning: "Synthetic educational guidance",
            red_flags: [],
          },
        },
      });
      return true;
    }
  });
  for (const url of [
    "/app/dashboard",
    "/app/analyze",
    "/app/consultations",
    "/app/profile",
    "/app/products",
    "/app/doctors",
    "/app/reviews",
    "/app/reviews/synthetic-case",
    "/app/notifications",
    "/app/appointments",
    "/app/admin/stats",
    "/app/admin/users",
    "/app/admin/products",
    "/app/admin/education",
    "/app/admin/dermatologists",
    "/app/admin/doctor-access",
    "/app/admin/review-activity",
  ])
    await check(url);
  doctorView = true;
  doctorViewForCapture = true;
  for (const url of [
    "/app/reviews?inbox=1",
    "/app/reviews/synthetic-case",
    "/app/appointments?doctor=1",
  ])
    await check(url);
});

const catalogProducts = Array.from({ length: 30 }, (_, index) => ({
  id: `catalog-${index}`, name: `Catalog ${String(index).padStart(3, "0")}`,
  category: "Moisturizer", suitable_skin_types: "Dry", ingredients: "glycerin",
  avoid_if_allergic_to: "nickel", created_at: "2026-11-01T00:00:00Z",
}));

function catalogResponse(route: Route, rows: unknown[]) {
  const query = new URL(route.request().url()).searchParams;
  const offset = Number(query.get("offset") ?? 0), limit = Number(query.get("limit") ?? 24);
  return { items: rows.slice(offset, offset + limit), total: rows.length, offset, limit,
    facets: { categories: ["Moisturizer"], skin_types: ["Dry"] } };
}

test("catalog paging and searches keep full-catalog cautions and reject stale results", async ({ page }) => {
  const started = deferred(), release = deferred(), finished = deferred();
  const requests: URLSearchParams[] = [];
  await mockApi(page, async (route, path) => {
    if (path === "/api/products") {
      const query = new URL(route.request().url()).searchParams;
      requests.push(query);
      if (query.get("search") === "obsolete") {
        started.resolve(); await release.promise;
        await route.fulfill({ json: catalogResponse(route, [{ ...catalogProducts[0], name: "Obsolete result" }]) }).catch(() => {});
        finished.resolve(); return true;
      }
      const rows = catalogProducts.filter(row => row.name.includes(query.get("search") ?? ""));
      await route.fulfill({ json: catalogResponse(route, rows) }); return true;
    }
    if (path === "/api/products/check-label") {
      await route.fulfill({ json: { warnings: [{ productName: "Off-page catalog caution", note: "Synthetic caution from Catalog 029" }], total: 1 } });
      return true;
    }
  });
  await page.goto("/app/products");
  await expect(page.getByRole("heading", { name: "Catalog 000", exact: true })).toBeVisible();
  const paginationAccessibility = await new AxeBuilder({ page }).include('nav[aria-label="Catalog pages"]').analyze();
  expect(paginationAccessibility.violations).toEqual([]);
  await page.getByLabel("Ingredients from the product packaging").fill("glycerin");
  await page.getByRole("button", { name: "Scan label", exact: true }).click();
  await expect(page.getByText("Off-page catalog caution", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Catalog 029", exact: true })).toBeVisible();
  await expect(page.getByLabel("Ingredients from the product packaging")).toHaveValue("glycerin");
  const search = page.getByLabel("Search products", { exact: true });
  await search.fill("Catalog 012");
  await expect(page.getByRole("heading", { name: "Catalog 012", exact: true })).toBeVisible();
  expect(requests.at(-1)?.get("offset")).toBe("0");
  expect(requests.every(query => query.get("paged") === "true" && query.get("limit") === "24")).toBe(true);
  await search.fill("obsolete"); await started.promise;
  await search.fill("Catalog 013");
  await expect(page.getByRole("heading", { name: "Catalog 013", exact: true })).toBeVisible();
  release.resolve(); await finished.promise; await settleResponse(page);
  await expect(page.getByText("Obsolete result", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Catalog 013", exact: true })).toBeVisible();
  await search.fill("");
  await expect(page.getByRole("heading", { name: "Catalog 000", exact: true })).toBeVisible();
  expect(requests.at(-1)?.get("offset")).toBe("0");
});

test("catalog failures keep general label checks without claiming complete results", async ({ page }) => {
  const started = deferred(), release = deferred(), finished = deferred();
  let delayed = false;
  await mockApi(page, async (route, path) => {
    if (path === "/api/products/check-label") {
      if (delayed) {
        started.resolve(); await release.promise;
        await route.fulfill({ json: { warnings: [{ productName: "Obsolete caution", note: "Old label" }], total: 1 } }).catch(() => {});
        finished.resolve();
      } else await route.fulfill({ status: 503, json: { detail: "Synthetic catalog failure" } });
      return true;
    }
  });
  await page.goto("/app/products");
  await expect(page.getByText("nickel", { exact: true })).toBeVisible();
  const label = page.getByLabel("Ingredients from the product packaging");
  await label.fill("hydrocortisone, nickel");
  await page.getByRole("button", { name: "Scan label", exact: true }).click();
  await expect(page.getByText("Steroid / corticosteroid cues", { exact: true })).toBeVisible();
  await expect(page.getByText("Profile overlap", { exact: true })).toBeVisible();
  await expect(page.getByText(/catalog cautions are unavailable/)).toBeVisible();
  await expect(page.getByText(/No patterned hits/)).toHaveCount(0);
  delayed = true; await page.getByRole("button", { name: "Scan label", exact: true }).click();
  await started.promise; await label.fill("new label"); release.resolve(); await finished.promise;
  await settleResponse(page);
  await expect(page.getByText("Obsolete caution", { exact: true })).toHaveCount(0);
  await expect(label).toHaveValue("new label");
});

test("admin pagination preserves drafts and never submits doctor approval", async ({ page }) => {
  const doctors = catalogProducts.map((row, index) => ({ id: `doctor-${index}`, full_name: `Dr ${row.name}`, is_active: true }));
  let approvals = 0;
  await mockApi(page, async (route, path) => {
    if (path === "/api/products") {
      await route.fulfill({ json: catalogResponse(route, catalogProducts) }); return true;
    }
    if (path === "/api/dermatologists/admin") {
      await route.fulfill({ json: catalogResponse(route, doctors) }); return true;
    }
    if (path === "/api/doctor-reviews/admin/access" && route.request().method() === "POST") {
      approvals++; await route.fulfill({ status: 400, json: { detail: "Unexpected submit" } }); return true;
    }
  });
  await page.goto("/app/admin/products");
  const name = page.getByLabel("Name *", { exact: true });
  await name.fill("Keep my unsaved draft");
  await expect(page.getByRole("button", { name: "Next page", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByText("Catalog 029", { exact: true })).toBeVisible();
  await expect(name).toHaveValue("Keep my unsaved draft");
  await page.goto("/app/admin/doctor-access");
  const listing = page.getByRole("combobox", { name: "Dermatologist listing", exact: true });
  await expect(listing).toBeEnabled(); await listing.selectOption("doctor-0");
  const email = page.getByLabel(/registered account email/);
  await email.fill("doctor@example.org");
  const reference = page.getByLabel("Registration and verification reference");
  await reference.fill("Verified reference"); await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(listing.locator('option[value="doctor-29"]')).toHaveCount(1);
  await expect(listing).toHaveValue("doctor-0");
  await expect(email).toHaveValue("doctor@example.org");
  await expect(reference).toHaveValue("Verified reference");
  await expect(page.getByRole("checkbox")).toBeChecked();
  expect(approvals).toBe(0);
});

test("decorative motion controls preserve the public journey", async ({ page }) => {
  await mockApi(page, undefined, false);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  const artwork = page.locator(".ds-hero-atmosphere");
  await expect(artwork).toHaveAttribute("data-running", "true");
  if (process.env.DERMASOUL_CAPTURE_DIR) {
    await page.evaluate(() => document.fonts.ready);
    await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR, { recursive: true });
    await page.screenshot({ path: path.join(process.env.DERMASOUL_CAPTURE_DIR, "home-motion-desktop.png"), fullPage: false });
  }
  await page.getByRole("button", { name: "Pause artwork" }).click();
  await expect(artwork).toHaveAttribute("data-running", "false");
  await expect.poll(() => artwork.evaluate(element => element.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length)).toBe(0);
  await page.getByRole("button", { name: "Play artwork" }).click();
  await expect(artwork).toHaveAttribute("data-running", "true");
  const explanation = page.locator(".ds-journey-details").first();
  await explanation.locator("summary").click();
  await expect(explanation).toHaveJSProperty("open", true);
  await expect(explanation.locator("p")).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(explanation).toHaveJSProperty("open", false);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(artwork).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Understand");
  await page.getByRole("link", { name: "Start an assessment", exact: true }).first().click();
  await expect(page).toHaveURL(/\/register$/);
});

test("dashboard decorative totals stay exact after a live refresh", async ({ page }) => {
  let counts = [12, 7, 3];
  await mockApi(page, async (route, path) => {
    if (path !== "/api/doctor-reviews/patient-dashboard") return;
    await route.fulfill({ json: { unanswered_questions: counts[0], new_feedback: counts[1], active_review_count: counts[2], attention: [], active_reviews: [], next_appointment: null } });
    return true;
  });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/app/dashboard");
  const totals = page.locator(".ds-stat .ds-count-value");
  const accessibleTotals = page.locator(".ds-stat strong .sr-only");
  await expect(accessibleTotals).toHaveText(["12", "7", "3"]);
  await expect(totals).toHaveText(["12", "7", "3"]);
  counts = [13, 0, 4];
  await page.getByRole("button", { name: "Refresh dashboard", exact: true }).click();
  await expect(accessibleTotals).toHaveText(["13", "0", "4"]);
  await expect(totals).toHaveText(["13", "0", "4"]);
});

test("analysis progress follows saved status and keeps image rejection recoverable", async ({ page }) => {
  let status = "queued";
  await mockApi(page, async (route, path) => {
    if (!path.startsWith("/api/diagnosis/jobs")) return;
    const job = { id: "motion-job", status, created_at: "2026-12-01T09:00:00Z", started_at: null, finished_at: null,
      attempts: 1, consultation_id: null, worker_available: true,
      error_message: status === "failed" ? "Can't detect a suitable skin image. Choose another photo." : null };
    await route.fulfill({ json: path === "/api/diagnosis/jobs" ? { items: [job] } : job });
    return true;
  });
  await page.goto("/app/analyze?job=motion-job");
  await expect(page.getByRole("list", { name: "Analysis progress" })).toBeVisible();
  await expect(page.locator(".ds-analysis-track [aria-current=step]")).toHaveText("Waiting in queue");
  status = "processing";
  await page.reload();
  await expect(page.locator(".ds-analysis-track [aria-current=step]")).toHaveText("Analyzing");
  status = "failed";
  await page.reload();
  await expect(page.locator(".ds-analysis-track [data-state=error]")).toHaveText("Could not complete");
  await expect(page.locator(".ds-analysis-track [aria-current=step]")).toHaveCount(0);
  await expect(page.getByRole("alert")).toContainText("Can't detect a suitable skin image");
  const accessibility = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(accessibility.violations.map(item => ({ id: item.id, nodes: item.nodes.map(node => node.target) }))).toEqual([]);
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.getByRole("button", { name: "Choose another photo", exact: true }).click();
  await expect(page).toHaveURL(/\/app\/analyze$/);
  await expect(page.locator("input[type=file]").first()).toBeAttached();
});

test("compact and touch screens keep lightweight artwork and adapt safely to desktop", async ({ page, browser }) => {
  await mockApi(page, undefined, false);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/"); await page.waitForLoadState("networkidle");
  await expect(page.locator(".ds-sculpture-fallback")).toBeVisible();
  await expect(page.locator(".ds-sculpture canvas")).toHaveCount(0);
  expect(await page.evaluate(() => performance.getEntriesByType("resource").some(entry => /\/three[^/]*\.js/.test(entry.name)))).toBe(false);
  await page.getByRole("button", { name: "Pause artwork" }).click();
  await expect(page.getByRole("button", { name: "Play artwork" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Play artwork" }).click();
  await page.setViewportSize({ width: 1440, height: 1000 });
  const webgl = await page.evaluate(() => !!document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true }));
  if (webgl) await expect(page.locator(".ds-sculpture")).toHaveAttribute("data-ready", "true");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".ds-sculpture canvas")).toHaveCount(0);
  const touchContext = await browser.newContext({ viewport: { width: 1440, height: 1000 }, hasTouch: true });
  try {
    const touch = await touchContext.newPage(); await mockApi(touch, undefined, false);
    await touch.goto("http://127.0.0.1:5175/"); await touch.waitForLoadState("networkidle");
    expect(await touch.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    await expect(touch.locator(".ds-sculpture-fallback")).toBeVisible();
    await expect(touch.locator(".ds-sculpture canvas")).toHaveCount(0);
    expect(await touch.evaluate(() => performance.getEntriesByType("resource").some(entry => /\/three[^/]*\.js/.test(entry.name)))).toBe(false);
  } finally { await touchContext.close(); }
});
