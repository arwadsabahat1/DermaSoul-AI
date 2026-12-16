import { test, expect } from "../../frontend/node_modules/@playwright/test/index.js";
import AxeBuilder from "../../frontend/node_modules/@axe-core/playwright/dist/index.js";
import fs from "node:fs/promises";
import path from "node:path";

test.beforeEach(async ({ page }) => {
  // This suite never contacts the real backend, database or email providers.
  await page.route("**/api/**", route => new URL(route.request().url()).pathname.startsWith("/api/") ? route.fulfill({ status: 401, json: { detail: "Not signed in" } }) : route.continue());
  await page.route("https://www.google.com/maps?**", route => route.fulfill({ contentType: "text/html", body: "<html><body>Isolated map fixture</body></html>" }));
});

test("public directory filters both cities, paginates and handles empty/hostile search as text", async ({ page }) => {
  await page.goto("/clinics");
  await expect(page.getByRole("heading", { name: "Care, closer to home." })).toBeVisible();
  await expect(page.getByRole("main").getByRole("status")).toContainText("60 clinics");
  await expect(page.locator(".ds-clinic-card")).toHaveCount(9);
  await page.getByRole("combobox", { name: "City", exact: true }).selectOption("Rawalpindi");
  await expect(page.getByRole("main").getByRole("status")).toContainText("30 clinics in Rawalpindi");
  await expect(page.locator(".ds-clinic-city-badge").filter({ hasText: "Islamabad" })).toHaveCount(0);
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByText("Page 2 of 4")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search clinics" }).fill('<img src=x onerror="alert(1)">');
  await expect(page.getByRole("heading", { name: "No clinics match those filters" })).toBeVisible();
  await expect(page.locator('img[src="x"]')).toHaveCount(0);
  await page.getByRole("button", { name: "Reset filters", exact: true }).click();
  await expect(page.getByRole("main").getByRole("status")).toContainText("60 clinics");
  await page.getByRole("searchbox", { name: "Search clinics" }).fill("Taskeen");
  await expect(page.getByRole("main").getByRole("status")).toContainText("1 clinic");
});

test("cards open from their image or title while map and comparison controls remain independent", async ({ page }) => {
  await page.goto("/clinics?category=obsolete");
  await expect(page.getByRole("combobox", { name: "Focus", exact: true })).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("status")).toContainText("60 clinics");
  await page.getByRole("searchbox", { name: "Search clinics" }).fill("Taskeen");
  expect(new URL(page.url()).searchParams.has("category")).toBe(false);
  const card = page.locator(".ds-clinic-card");
  await expect(card).toHaveCount(1);
  const dialog = page.getByRole("dialog");
  for (const target of [card.locator(".ds-clinic-card-visual"), card.getByRole("heading")]) {
    await target.scrollIntoViewIfNeeded();
    const box = await target.boundingBox();
    expect(box).not.toBeNull();
    // A real pointer click checks the stretched button's full-card hit area.
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await expect(dialog).toBeVisible();
    await expect(dialog.locator("iframe")).toHaveCount(0);
    await page.keyboard.press("Escape");
  }
  await card.getByRole("checkbox").check();
  await expect(dialog).toHaveCount(0);
  await expect(card.getByRole("checkbox")).toBeChecked();
  await card.getByRole("button", { name: /^View map for/ }).click();
  await expect(dialog.locator("iframe")).toHaveCount(1);
  await page.keyboard.press("Escape");
  const details = card.getByRole("button", { name: "View clinic", exact: true });
  await details.focus();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
});

test("comparison caps at three, keeps selections across filters and restores keyboard focus", async ({ page }) => {
  await page.goto("/clinics");
  const choices = page.getByRole("checkbox");
  for (let i = 0; i < 3; i++) await choices.nth(i).check();
  await expect(choices.nth(3)).toBeDisabled();
  await page.getByRole("combobox", { name: "City", exact: true }).selectOption("Rawalpindi");
  await expect(page.getByText("3/3 selected", { exact: true })).toBeVisible();
  const trigger = page.getByRole("button", { name: "Compare clinics", exact: true });
  await trigger.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("table")).toBeVisible();
  await expect(dialog.getByRole("columnheader")).toHaveCount(4);
  await expect(dialog.getByRole("rowheader", { name: "Reported rating" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(page.getByRole("complementary", { name: "Selected clinics" })).toHaveCount(0);
  await expect(choices.first()).toBeEnabled();
});

test("details show provenance and map loads automatically on opening its view; directions escape user input safely", async ({ page }) => {
  await page.goto("/clinics?search=Taskeen");
  const trigger = page.getByRole("button", { name: "View clinic", exact: true });
  await trigger.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Google score claimed by clinic");
  await expect(dialog).toContainText("not live Google data");
  await expect(dialog.locator(".ds-clinic-gallery img")).toHaveCount(2);
  await expect(dialog.locator("iframe")).toHaveCount(0);
  await page.route("https://www.google.com/maps?**", route => route.fulfill({ contentType: "text/html", body: "<html><body>Isolated map fixture</body></html>" }));
  await dialog.getByRole("button", { name: /Location & directions/ }).click();
  await expect(dialog.getByRole("button", { name: "Load Google map" })).toHaveCount(0);
  await expect(dialog.locator("iframe")).toHaveAttribute("src", /^https:\/\/www\.google\.com\/maps\?/);
  await dialog.getByRole("textbox", { name: "Starting point" }).fill("F-8 & clinic=<script>");
  const href = await dialog.getByRole("link", { name: "Get directions", exact: true }).getAttribute("href");
  expect(new URL(href!).origin).toBe("https://www.google.com");
  expect(new URL(href!).searchParams.get("origin")).toBe("F-8 & clinic=<script>");
  await expect(dialog.getByRole("link", { name: "Get directions", exact: true })).toHaveAttribute("rel", "noopener noreferrer");
  await expect(dialog).toContainText("Directions open in Google Maps");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
});

test("directory and detail popup are accessible, reduced motion is honoured, and mobile stays within viewport", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/clinics?search=Taskeen");
  await expect(page.locator(".ds-clinic-card")).toHaveCSS("animation-name", "none");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  let report = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(report.violations).toEqual([]);
  await fs.mkdir(path.resolve("../.tools/clinic-research/ui-checks"), { recursive: true });
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/mobile.png"), fullPage: true });
  await page.getByRole("button", { name: "View clinic", exact: true }).click();
  report = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(report.violations).toEqual([]);
  await expect(page.getByRole("button", { name: "Close clinic dialog" })).toBeFocused();
  expect(await page.getByRole("dialog").evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/mobile-dialog.png") });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  for (let i = 0; i < 3; i++) await page.getByRole("checkbox").nth(i).check();
  await page.getByRole("button", { name: "Compare clinics", exact: true }).click();
  expect(await page.getByRole("dialog").evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  const comparison = page.getByRole("region", { name: "Clinic comparison table" });
  expect(await comparison.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true);
  report = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(report.violations).toEqual([]);
});

test("workspace navigation exposes clinics without changing approved-doctor routes", async ({ page }) => {
  await page.unroute("**/api/**");
  await page.route("**/api/**", route => {
    const endpoint = new URL(route.request().url()).pathname;
    if (!endpoint.startsWith("/api/")) return route.continue();
    return route.fulfill({ json: endpoint === "/api/auth/me" ? { id: "clinic-fixture", email: "fixture@example.org", role: "user", is_active: true, email_verified: true } : endpoint.endsWith("workspace") ? { doctor: null, unread_count: 0 } : [] });
  });
  await page.goto("/app/clinics");
  await expect(page.getByRole("heading", { name: "Care, closer to home." })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("link", { name: "Find a clinic" })).toHaveAttribute("href", "/app/clinics");
  await expect(page.locator('a[href="/app/doctors"]').first()).toBeVisible();
});

test("desktop visual and public navigation", async ({ page }) => {
  await page.goto("/clinics");
  await expect(page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Find a clinic" })).toHaveAttribute("aria-current", "page");
  await expect(page.locator(".ds-clinic-card")).toHaveCount(9);
  await fs.mkdir(path.resolve("../.tools/clinic-research/ui-checks"), { recursive: true });
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/desktop.png"), fullPage: true, animations: "disabled" });
});

test("clinic popup places aggregate below name and previews five attributed reviews with a Google Maps fallback", async ({ page }) => {
  await page.goto("/clinics?search=Shumaila");
  await page.getByRole("button", { name: "View clinic", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const head = dialog.locator(".ds-clinic-dialog-head");
  const heading = head.getByRole("heading", { name: /Dermalase/ });
  await expect(head.locator(".ds-clinic-heading-rating")).toBeVisible();
  const h = await heading.boundingBox();
  const score = await head.locator(".ds-clinic-rating").boundingBox();
  expect(score!.y).toBeGreaterThan(h!.y + h!.height);
  await expect(head.locator(".ds-clinic-stars > .ds-clinic-star")).toHaveCount(5);
  const reviews = dialog.getByRole("region", { name: "Clinic review preview" });
  await expect(reviews.locator(".ds-clinic-review")).toHaveCount(5);
  await expect(reviews.getByText("5 reviews shown", { exact: true })).toBeVisible();
  await expect(reviews.getByText("S Bano", { exact: true })).toBeVisible();
  await expect(reviews.getByRole("link", { name: /Review summary/ })).toHaveCount(5);
  const more = reviews.getByRole("link", { name: "Read more reviews on Google Maps" });
  expect(new URL((await more.getAttribute("href"))!).origin).toBe("https://www.google.com");
  await expect(more).toHaveAttribute("target", "_blank");
  await expect(more).toHaveAttribute("rel", "noopener noreferrer");
  for (const img of await dialog.locator(".ds-clinic-gallery img").all()) {
    await expect(img).toBeVisible();
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(0);
  }
  expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
  await fs.mkdir(path.resolve("../.tools/clinic-research/ui-checks"), { recursive: true });
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/review-popup.png") });
  await page.keyboard.press("Escape");
  await page.getByRole("searchbox", { name: "Search clinics" }).fill("Aesthetics Lounge");
  await page.getByRole("button", { name: "View clinic", exact: true }).first().click();
  await expect(dialog.locator(".ds-clinic-review")).toHaveCount(0);
  await expect(dialog.getByText(/haven’t sourced review text/)).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Read more reviews on Google Maps" })).toBeVisible();
});

test("clinic logos and clinician portraits are labelled and clinic-specific images load", async ({ page }) => {
  await page.goto("/clinics?search=DMD");
  const card = page.locator(".ds-clinic-card");
  await expect(card).toHaveCount(1);
  await expect(card.getByText("Clinic / brand logo", { exact: true })).toBeVisible();
  await expect(card.locator("img")).toHaveAttribute("src", /^\/images\/clinics\/ISB-05-/);
  await expect(card.locator("img")).toHaveCSS("object-fit", "contain");
  await card.locator("img").scrollIntoViewIfNeeded();
  await expect.poll(() => card.locator("img").evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(0);
  await card.getByRole("button", { name: "View clinic", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("link", { name: "Clinic logo · Dr. Mubashir Daha website" })).toBeVisible();
  expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
  await fs.mkdir(path.resolve("../.tools/clinic-research/ui-checks"), { recursive: true });
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/clinic-logo-popup.png") });
  await page.keyboard.press("Escape");
  await page.getByRole("searchbox", { name: "Search clinics" }).fill("Laserase");
  await expect(card.getByText("Clinician portrait", { exact: true })).toBeVisible();
  await expect(card.locator("img")).toHaveAttribute("alt", /Farid Ur Rehman/);
  await expect(card.locator("img")).toHaveAttribute("src", /^\/images\/clinics\/RWP-08-/);
});

test("comparison filters details and returns from clinic/map without losing selections or focus", async ({ page }) => {
  await page.goto("/clinics?city=Islamabad&search=Aesthetics+Lounge");
  await expect(page.locator(".ds-clinic-card")).toHaveCount(2);
  await page.getByRole("checkbox").nth(0).check();
  await page.getByRole("checkbox").nth(1).check();
  const trigger = page.getByRole("button", { name: "Compare clinics", exact: true });
  await trigger.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Find the fit for you." })).toBeVisible();
  await expect(dialog.locator("iframe")).toHaveCount(0);
  const sections = dialog.getByRole("group", { name: "Comparison sections" });
  await sections.getByRole("button", { name: "Services", exact: true }).click();
  await expect(sections.getByRole("button", { name: "Services", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(dialog.getByRole("rowheader", { name: "Listed services", exact: true })).toBeVisible();
  await expect(dialog.getByRole("rowheader", { name: "Phone", exact: true })).toHaveCount(0);
  await dialog.getByRole("checkbox", { name: "Show differences only" }).check();
  await expect(dialog.getByRole("rowheader", { name: "Clinic focus", exact: true })).toBeVisible();
  await sections.getByRole("button", { name: "Contact & hours", exact: true }).click();
  await expect(dialog.getByRole("rowheader", { name: "City & address", exact: true })).toBeVisible();
  await expect(dialog.getByRole("rowheader", { name: "Website", exact: true })).toHaveCount(0); // Same official website hidden by differences filter.
  await expect(dialog.getByRole("rowheader", { name: "Listed services", exact: true })).toHaveCount(0);
  await sections.getByRole("button", { name: "All details", exact: true }).click();
  await dialog.getByRole("checkbox", { name: "Show differences only" }).uncheck();
  expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze()).violations).toEqual([]);
  await fs.mkdir(path.resolve("../.tools/clinic-research/ui-checks"), { recursive: true });
  await page.screenshot({ path: path.resolve("../.tools/clinic-research/ui-checks/interactive-comparison.png") });
  await dialog.getByRole("button", { name: /^View clinic details for/ }).first().click();
  await expect(dialog.getByRole("button", { name: "Back to comparison", exact: true })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Close clinic dialog" })).toBeFocused();
  await dialog.getByRole("button", { name: "Back to comparison", exact: true }).click();
  await expect(dialog.getByRole("columnheader")).toHaveCount(3);
  await dialog.getByRole("button", { name: /^View map for/ }).first().click();
  await expect(dialog.locator("iframe")).toHaveCount(1);
  await expect(dialog.getByRole("button", { name: "Load Google map" })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Back to comparison", exact: true }).click();
  await expect(dialog.locator("iframe")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Change clinics", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(page.getByRole("checkbox").nth(0)).toBeChecked();
  await expect(page.getByRole("checkbox").nth(1)).toBeChecked();
});

test("card map opens automatically and a slow provider offers retry and external directions", async ({ page }) => {
  await page.clock.install();
  let allowMap = false;
  await page.route("https://www.google.com/maps?**", route => {
    if (allowMap) return route.fulfill({ contentType: "text/html", body: "<html><body>Retried map fixture</body></html>" });
    // Hold this provider response to exercise the timeout, without contacting Google.
  });
  await page.goto("/clinics?search=Taskeen");
  await page.getByRole("button", { name: /^View map for/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("iframe")).toHaveAttribute("loading", "eager");
  await expect(dialog.getByText("Opening Google Maps…", { exact: true })).toBeVisible();
  await page.clock.fastForward(12_100);
  await expect(dialog.getByText(/The map is taking longer/)).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Get directions", exact: true })).toBeVisible();
  allowMap = true;
  await dialog.getByRole("button", { name: "Retry map", exact: true }).click();
  await expect(dialog.locator(".ds-clinic-map-frame")).toHaveAttribute("aria-busy", "false");
  await expect(dialog.getByText(/The map is taking longer/)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});
