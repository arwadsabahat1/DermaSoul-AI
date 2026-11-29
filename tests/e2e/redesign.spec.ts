import {
  test,
  expect,
  type Page,
} from "../../frontend/node_modules/@playwright/test/index.js";
import fs from "node:fs/promises";
import path from "node:path";

const captureDirectory = process.env.DERMASOUL_CAPTURE_DIR;
async function capture(page: Page, name: string) {
  if (!captureDirectory) return;
  await fs.mkdir(captureDirectory, { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: path.join(captureDirectory, name + ".png"),
    fullPage: false,
  });
}
async function noOverflow(page: Page) {
  // Viewport changes and web fonts settle on a browser frame; assert the settled layout.
  await expect(async () => {
    const layout = await page.evaluate(() => ({
      viewport: innerWidth,
      width: document.documentElement.scrollWidth,
      overflowing: [...document.querySelectorAll("body *")]
        .filter(
          (element) =>
            element.getBoundingClientRect().right > innerWidth + 1 &&
            element.getBoundingClientRect().width > 0,
        )
        .map((element) => ({
          tag: element.tagName,
          className: element.getAttribute("class"),
          width: element.getBoundingClientRect().width,
        }))
        .slice(0, 10),
    }));
    expect(layout.width, JSON.stringify(layout)).toBeLessThanOrEqual(
      layout.viewport,
    );
  }).toPass({ timeout: 5000 });
}
async function login(page: Page, name = "patient") {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(name + "@example.org");
  await page.getByLabel("Password", { exact: true }).fill("IsolatedTest123!");
  await page.getByRole("button", { name: "Sign in securely" }).click();
  await expect(page).toHaveURL(/\/app\//);
}

test("public navigation works with a keyboard, mobile menu, and unavailable WebGL", async ({
  page,
}) => {
  // Unsupported graphics must leave the homepage and navigation usable.
  await page.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      ...args: Parameters<typeof getContext>
    ) {
      if (String(args[0]).startsWith("webgl")) return null;
      return getContext.apply(this, args);
    } as typeof getContext;
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Understand",
  );
  await expect(page.locator(".ds-home-hero")).toHaveCSS("display", "grid");
  await expect(page.locator(".ds-sculpture-fallback")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause artwork" })).toHaveCount(
    0,
  );
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Skip to content" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  const search = page.getByRole("button", {
    name: "Search skin library",
    exact: true,
  });
  await search.click();
  await expect(
    page.getByRole("textbox", { name: "Search skin library" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(search).toBeFocused();
  await search.click();
  await page
    .getByRole("textbox", { name: "Search skin library" })
    .fill("eczema");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/\/conditions\?search=eczema$/);
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toContainText(
      "Understand",
    );
    await noOverflow(page);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, "home-mobile-fallback");
  await page.getByRole("button", { name: "Open menu", exact: true }).click();
  await page
    .getByRole("navigation", { name: "Mobile navigation" })
    .getByRole("link", { name: "Sign in", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Sign in securely" }),
  ).toBeVisible();
  await noOverflow(page);
  await capture(page, "login-mobile");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture(page, "login-desktop");
});

test("homepage artwork loads separately and can be paused without affecting navigation", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 1440, height: 1000 });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  const webgl = await page.evaluate(
    () => !!document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true }),
  );
  if (webgl)
    await expect(page.locator(".ds-sculpture")).toHaveAttribute(
      "data-ready",
      "true",
    );
  else await expect(page.locator(".ds-sculpture-fallback")).toBeVisible();
  if (webgl)
    await page
      .locator(".ds-sculpture canvas")
      .evaluate((element) =>
        element.setAttribute("data-test-instance", "original"),
      );
  await page.getByRole("button", { name: "Pause artwork" }).click();
  await expect(
    page.getByRole("button", { name: "Play artwork" }),
  ).toHaveAttribute("aria-pressed", "true");
  if (webgl)
    await expect(page.locator(".ds-sculpture")).toHaveAttribute(
      "data-ready",
      "true",
    );
  if (webgl)
    await expect(page.locator(".ds-sculpture canvas")).toHaveAttribute(
      "data-test-instance",
      "original",
    );
  await capture(page, "home-desktop");
  await page.getByRole("button", { name: "Play artwork" }).click();
  await expect(
    page.getByRole("button", { name: "Pause artwork" }),
  ).toHaveAttribute("aria-pressed", "false");
  if (webgl)
    await expect(page.locator(".ds-sculpture canvas")).toHaveAttribute(
      "data-test-instance",
      "original",
    );
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".ds-sculpture canvas")).toHaveCount(0);
  await expect(page.locator(".ds-sculpture-fallback")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause artwork" })).toHaveCount(
    0,
  );
  await page
    .getByRole("link", { name: "Start an assessment", exact: true })
    .first()
    .click();
  await expect(page).toHaveURL(/\/register$/);
  expect(errors).toEqual([]);
});

test("patient workspace remains responsive and all destinations are reachable on mobile", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(
    page.getByRole("heading", { name: "Needs your attention" }),
  ).toBeVisible();
  await capture(page, "dashboard-desktop");
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 844 });
    await noOverflow(page);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, "dashboard-mobile");
  await page.getByRole("button", { name: "Open workspace menu" }).click();
  const menu = page.getByRole("navigation", { name: "All workspace pages" });
  await expect(menu.getByRole("link", { name: "Appointments" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "Open workspace menu" }),
  ).toBeFocused();
  await page.getByRole("button", { name: "Open workspace menu" }).click();
  await menu.getByRole("link", { name: "Appointments" }).click();
  await expect(page).toHaveURL(/\/app\/appointments$/);
  await expect(menu).toHaveCount(0);
  await page.goto("/app/dashboard");
  await expect(
    page.getByRole("heading", { name: "Needs your attention" }),
  ).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page
    .getByRole("navigation", { name: "Quick navigation" })
    .getByRole("link", { name: "Analyze", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Skin condition analysis" }),
  ).toBeInViewport();
  for (const route of [
    "analyze",
    "consultations",
    "consultations/saved-assessment",
    "reviews",
    "appointments",
    "doctors",
    "notifications",
    "profile",
  ]) {
    await page.goto("/app/" + route);
    await expect(
      page.getByRole("main").getByRole("heading", { level: 1 }),
    ).toBeVisible();
    await noOverflow(page);
    if (route === "analyze") await capture(page, "analysis-mobile");
  }
  await page.getByRole("button", { name: "Open workspace menu" }).click();
  await page
    .getByRole("button", { name: "Log out", exact: true })
    .filter({ visible: true })
    .click();
  await expect(page).not.toHaveURL(/\/app\//);
  expect(errors).toEqual([]);
});

test("dashboard preserves action links, waiting states, and appointment confirmation meaning", async ({
  page,
}) => {
  // Deliberately synthetic response to cover populated presentation without live patient writes.
  await page.route("**/api/doctor-reviews/patient-dashboard", (route) =>
    route.fulfill({
      json: {
        unanswered_questions: 1,
        new_feedback: 1,
        active_review_count: 1,
        attention: [
          {
            id: "q",
            kind: "question",
            review_id: "sample-case",
            doctor_name: "Dr Synthetic Test",
            question_count: 1,
            notification_id: null,
            created_at: "2026-11-20T09:00:00Z",
          },
          {
            id: "f",
            kind: "feedback",
            review_id: "sample-case",
            doctor_name: "Dr Synthetic Test",
            question_count: 0,
            notification_id: null,
            created_at: "2026-11-20T10:00:00Z",
          },
        ],
        active_reviews: [
          {
            id: "sample-case",
            doctor_name: "Dr Synthetic Test",
            status: "in_review",
            doctor_available: true,
            unanswered_questions: 1,
            latest_activity_at: "2026-11-20T10:00:00Z",
          },
        ],
        next_appointment: {
          id: "sample-appointment",
          review_id: "sample-case",
          status: "requested",
          doctor_name: "Dr Synthetic Test",
          starts_at: "2026-12-01T09:00:00Z",
          ends_at: "2026-12-01T09:30:00Z",
          mode: "in_person",
        },
      },
    }),
  );
  await login(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(
    page.getByRole("link", { name: "Answer question", exact: true }),
  ).toHaveAttribute(
    "href",
    "/app/reviews/sample-case?questions=unanswered#questions",
  );
  await expect(
    page.getByRole("link", { name: "Read feedback", exact: true }),
  ).toHaveAttribute("href", "/app/reviews/sample-case#feedback");
  await expect(
    page.getByText("Waiting for your answer", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Requested · Awaiting confirmation", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Your doctor has not confirmed this appointment yet."),
  ).toBeVisible();
  await capture(page, "dashboard-populated-synthetic");
  await page.setViewportSize({ width: 390, height: 844 });
  await noOverflow(page);
  await capture(page, "dashboard-populated-mobile-synthetic");
});

test("workspace navigation keeps patient, doctor, and admin destinations distinct", async ({
  page,
  browser,
}) => {
  await login(page);
  await expect(
    page
      .getByRole("navigation", { name: "Workspace", exact: true })
      .getByRole("link", { name: "Admin", exact: true }),
  ).toHaveCount(0);
  await page.goto("/app/admin/stats");
  await expect(page).toHaveURL(/\/app\/analyze$/);
  for (const account of ["doctor", "admin"]) {
    const context = await browser.newContext({
      baseURL: "http://127.0.0.1:5175",
      reducedMotion: "reduce",
      viewport: { width: 1440, height: 1000 },
    });
    try {
      const rolePage = await context.newPage();
      await login(rolePage, account);
      const nav = rolePage.getByRole("navigation", {
        name: "Workspace",
        exact: true,
      });
      if (account === "doctor") {
        await nav
          .getByRole("link", { name: "Doctor inbox", exact: true })
          .click();
        await expect(
          rolePage.getByRole("heading", {
            name: "Doctor case inbox",
            exact: true,
          }),
        ).toBeVisible();
        await expect(
          nav.getByRole("link", { name: "Doctor inbox", exact: true }),
        ).toHaveAttribute("aria-current", "page");
        await expect(
          nav.getByRole("link", { name: "My reviews", exact: true }),
        ).not.toHaveAttribute("aria-current", "page");
        await capture(rolePage, "doctor-inbox-synthetic");
        const cases = await (
          await rolePage.request.get(
            "/api/doctor-reviews/cases?scope=received&offset=0&limit=20",
          )
        ).json();
        if (cases.items.length) {
          await rolePage.goto("/app/reviews/" + cases.items[0].id);
          await expect(
            rolePage.getByRole("heading", {
              name: "Case timeline",
              exact: true,
            }),
          ).toBeVisible();
          await capture(rolePage, "case-timeline-synthetic");
        }
      } else {
        await nav.getByRole("link", { name: "Admin", exact: true }).click();
        await expect(rolePage).toHaveURL(/\/app\/admin\/stats$/);
        await expect(
          rolePage.getByRole("heading", {
            name: "Platform operations and governance",
            exact: true,
          }),
        ).toBeVisible();
        await noOverflow(rolePage);
        await capture(rolePage, "admin-overview-synthetic");
      }
    } finally {
      await context.close();
    }
  }
});
