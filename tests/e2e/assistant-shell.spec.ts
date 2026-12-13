import { test, expect, type Page } from "../../frontend/node_modules/@playwright/test/index.js";
import AxeBuilder from "../../frontend/node_modules/@axe-core/playwright/dist/index.js";
import fs from "node:fs/promises";
import path from "node:path";

const initialUser = { id: "assistant-patient-a", email: "assistant-a@example.org", role: "user", is_active: true, email_verified: true };
async function signedIn(page: Page, current = () => initialUser, isDoctor = false) {
  await page.route("**/api/**", route => {
    const endpoint = new URL(route.request().url()).pathname;
    // The dev-server's /src/api/*.ts imports must not be mistaken for API requests.
    if (!endpoint.startsWith("/api/")) return route.continue();
    const responses: Record<string, unknown> = {
      "/api/auth/me": current(), "/api/auth/csrf": { csrf_token: "synthetic-csrf" },
      "/api/auth/logout": {}, "/api/profile/me": { id: "synthetic-profile", user_id: current().id, full_name: "Synthetic", known_allergies: "nickel", revision: "a".repeat(64) },
      "/api/doctor-reviews/workspace": { doctor: isDoctor ? { doctor_name: "Synthetic doctor" } : null, unread_count: 0 },
      "/api/doctor-reviews/patient-dashboard": { unanswered_questions: 0, new_feedback: 0, active_review_count: 0, attention: [], active_reviews: [], next_appointment: null },
      "/api/products": { items: [], total: 0, offset: 0, limit: 24, facets: { categories: [], skin_types: [] } },
      "/api/diagnosis/jobs": { items: [] }, "/api/consultations": { items: [], total: 0 },
    };
    return route.fulfill({ json: responses[endpoint] ?? [] });
  });
}
const openChat = async (page: Page) => {
  await page.getByRole("button", { name: "Open care assistant", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Care assistant", exact: true });
  await expect(dialog).toBeVisible();
  return dialog;
};

test("assistant popup preserves form drafts and answers locally without sending or executing message content", async ({ page }) => {
  await signedIn(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  const requestBodies: string[] = [];
  page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) requestBodies.push(request.postData() ?? ""); });
  await page.goto("/app/products");
  const label = page.getByRole("textbox", { name: "Ingredients from the product packaging", exact: true });
  await label.fill("Keep my existing product draft");
  const popup = await openChat(page);
  await expect(popup).toHaveCSS("animation-name", "ds-assistant-enter");
  await expect(popup).toContainText("Fixed answers · No LLM");
  await expect(popup.getByLabel("Your message", { exact: true })).toBeFocused();
  const text = '<img src=x onerror="window.__unsafe=true">private-message-marker';
  await popup.getByLabel("Your message", { exact: true }).fill(text);
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.getByRole("status")).toContainText("Response ready");
  await expect(popup.locator(".ds-assistant-answer")).toContainText("cannot diagnose symptoms");
  await expect(popup.locator(".ds-assistant-thinking")).toHaveCount(0);
  await expect(popup.locator(".ds-assistant-orb")).toHaveAttribute("data-busy", "false");
  await expect(popup.locator(".ds-assistant-question p")).toHaveText(text);
  await expect(popup.locator(".ds-assistant-question img")).toHaveCount(0);
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await expect(popup.getByRole("button", { name: "Retry this message", exact: true })).toHaveCount(0);
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(1);
  await popup.getByLabel("Your message", { exact: true }).fill("Keep this local draft");
  expect(requestBodies.some(body => body.includes("private-message-marker"))).toBe(false);
  expect(await page.evaluate(() => ({ local: Object.values(localStorage).some(value => value.includes("private-message-marker")), session: Object.values(sessionStorage).some(value => value.includes("private-message-marker")) }))).toEqual({ local: false, session: false });
  await page.keyboard.press("Escape");
  await expect(popup).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Open care assistant", exact: true })).toBeFocused();
  await expect(label).toHaveValue("Keep my existing product draft");
  await openChat(page);
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("Keep this local draft");
  // Closing animation must release the modal, then reopening must retain only this draft.
  for (let cycle = 0; cycle < 2; cycle++) {
    await popup.getByRole("button", { name: "Close care assistant", exact: true }).click();
    await expect(page.locator(".ds-assistant-panel")).toHaveJSProperty("open", false);
    await expect(page.getByRole("button", { name: "Open care assistant", exact: true })).toBeFocused();
    await openChat(page);
    await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("Keep this local draft");
  }
  await popup.getByRole("button", { name: "Clear chat", exact: true }).click();
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0);
});

test("assistant popup matches desktop and mobile accessibility and stays above navigation", async ({ page }) => {
  await signedIn(page); await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/app/dashboard"); const popup = await openChat(page);
  await expect(popup).toHaveCSS("animation-name", "none");
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    const result = await new AxeBuilder({ page }).include(".ds-assistant-panel").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(result.violations.map(item => ({ id: item.id, nodes: item.nodes.map(node => node.target) }))).toEqual([]);
    expect(await popup.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    const bounds = await popup.boundingBox();
    expect(bounds!.x).toBeGreaterThanOrEqual(0); expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width + 1);
    if (process.env.DERMASOUL_CAPTURE_DIR) {
      await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR, { recursive: true });
      await page.screenshot({ path: path.join(process.env.DERMASOUL_CAPTURE_DIR, `assistant-${width}.png`) });
    }
  }
  await popup.getByRole("button", { name: "How do I start an assessment?", exact: true }).click();
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("How do I start an assessment?");
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.getByRole("button", { name: "Open new analysis", exact: true })).toBeVisible();
  const answered = await new AxeBuilder({ page }).include(".ds-assistant-panel").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(answered.violations.map(item => item.id)).toEqual([]);
  await expect(popup.locator(".ds-assistant-orb-core")).toBeVisible();
  expect(await popup.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.setViewportSize({ width: 390, height: 520 });
  await popup.getByRole("button", { name: "Close care assistant", exact: true }).click();
  const trigger = await page.getByRole("button", { name: "Open care assistant", exact: true }).boundingBox();
  const nav = await page.getByRole("navigation", { name: "Quick navigation" }).boundingBox();
  expect(trigger!.y + trigger!.height).toBeLessThan(nav!.y);
  await openChat(page); await page.emulateMedia({ forcedColors: "active" });
  await expect(popup.getByLabel("Your message", { exact: true })).toBeVisible();
  await expect(popup.getByRole("button", { name: "Close care assistant", exact: true })).toBeVisible();
});

test("assistant clears thread on clear, navigation, refresh and account changes", async ({ page }) => {
  let activeUser = initialUser;
  await signedIn(page, () => activeUser);
  await page.goto("/app/dashboard"); let popup = await openChat(page);
  await popup.getByLabel("Your message", { exact: true }).fill("Old context draft");
  await popup.getByRole("button", { name: "Clear chat", exact: true }).click();
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await expect(popup.getByRole("combobox")).toHaveCount(0);
  await popup.locator("summary", { hasText: "About this guide" }).click();
  await expect(popup.getByText(/Messages stay in browser memory/)).toBeVisible();
  await popup.getByLabel("Your message", { exact: true }).fill("Old route draft");
  await page.keyboard.press("Escape");
  await page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("link", { name: "OTC shelf", exact: true }).click();
  await expect(page).toHaveURL(/\/app\/products$/);
  await expect(page.getByRole("heading", { name: "Skincare, with the details up front", exact: true })).toBeVisible();
  popup = await openChat(page); await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await popup.getByLabel("Your message", { exact: true }).fill("Before reload");
  await page.reload(); popup = await openChat(page);
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await popup.getByLabel("Your message", { exact: true }).fill("Account A private marker");
  activeUser = { ...initialUser, id: "assistant-patient-b", email: "assistant-b@example.org" };
  await page.evaluate(() => { const channel = new BroadcastChannel("dermasoul-auth"); channel.postMessage("changed"); channel.close(); });
  await expect(popup).not.toBeVisible();
  await expect(page.locator(".ds-sidebar-account p")).toHaveText("assistant-b@example.org");
  popup = await openChat(page);
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("");
  await page.evaluate(() => window.dispatchEvent(new Event("dermasoul:session-ended")));
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("button", { name: "Open care assistant", exact: true })).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText("Account A private marker");
});

test("an unavailable assistant chunk leaves the workspace usable", async ({ page }) => {
  await signedIn(page);
  await page.route("**/*AssistantPanel*", route => route.abort());
  await page.goto("/app/dashboard");
  await page.getByRole("button", { name: "Open care assistant", exact: true }).click();
  const failure = page.getByRole("alert").filter({ hasText: "The assistant could not open" });
  await expect(failure).toBeVisible();
  await expect(page.getByRole("heading", { name: "My dashboard", exact: true })).toBeVisible();
  await failure.getByRole("button", { name: "Dismiss", exact: true }).click();
  await expect(failure).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Open care assistant", exact: true })).toBeFocused();
});

test("app guide opens an approved screen only after a click, and keeps existing unsaved-form warnings", async ({ page }) => {
  await signedIn(page); await page.emulateMedia({ reducedMotion: "reduce" });
  const mutations: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).pathname.startsWith("/api/") && !["GET", "HEAD"].includes(request.method())) mutations.push(request.url());
  });
  await page.goto("/app/profile");
  const name = page.getByRole("textbox", { name: "Full name", exact: true });
  await name.fill("Unsaved synthetic name");
  const popup = await openChat(page);
  await popup.getByLabel("Your message", { exact: true }).fill("How do I share an assessment?");
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.locator(".ds-assistant-answer")).toContainText("sharing consent");
  await expect(page).toHaveURL(/\/app\/profile$/);
  expect(mutations).toEqual([]);
  await expect(popup.locator(".ds-assistant-answer a")).toHaveCount(0);
  // Opening a route uses React Router, so the existing form blocker remains authoritative.
  const cancelWarning = page.waitForEvent("dialog").then(async dialog => {
    expect(dialog.message()).toContain("unsaved changes"); await dialog.dismiss();
  });
  await popup.getByRole("button", { name: "Open assessment history", exact: true }).click(); await cancelWarning;
  await expect(page).toHaveURL(/\/app\/profile$/);
  await expect(popup).toBeVisible();
  await popup.getByRole("button", { name: "Close care assistant", exact: true }).click();
  await expect(name).toHaveValue("Unsaved synthetic name");
  await openChat(page);
  const acceptWarning = page.waitForEvent("dialog").then(dialog => dialog.accept());
  await popup.getByRole("button", { name: "Open assessment history", exact: true }).click(); await acceptWarning;
  await expect(page).toHaveURL(/\/app\/consultations$/);
  const fresh = await openChat(page);
  await expect(fresh.locator(".ds-assistant-turns > li")).toHaveCount(0);
  expect(mutations).toEqual([]);
});

test("app guide limits privileged buttons to the authenticated workspace capabilities", async ({ page }) => {
  let user = initialUser;
  await signedIn(page, () => user, true); await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/app/dashboard");
  await expect(page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("link", { name: "Doctor inbox", exact: true })).toBeVisible();
  let popup = await openChat(page);
  await popup.getByLabel("Your message", { exact: true }).fill("How do I publish a doctor review?");
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.locator(".ds-assistant-answer")).toContainText("Start review");
  await expect(popup.getByRole("button", { name: "Open doctor inbox", exact: true })).toBeVisible();
  await popup.getByLabel("Your message", { exact: true }).fill("Where can I manage users?");
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("not available");
  await expect(popup.getByRole("button", { name: "Open user management", exact: true })).toHaveCount(0);
  user = { ...initialUser, id: "assistant-admin", email: "assistant-admin@example.org", role: "admin" };
  await page.evaluate(() => { const channel = new BroadcastChannel("dermasoul-auth"); channel.postMessage("changed"); channel.close(); });
  await expect(page.locator(".ds-sidebar-account p")).toHaveText(user.email);
  popup = await openChat(page);
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0);
  await popup.getByLabel("Your message", { exact: true }).fill("How does doctor approval work?");
  await popup.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(popup.getByRole("button", { name: "Open doctor access", exact: true })).toBeVisible();
  // The button is only navigation: approval still requires the existing admin screen/API.
  await expect(page).toHaveURL(/\/app\/dashboard$/);
});

test("knowledge replies cite fixed excerpts, clarify named conditions and never fetch private records", async ({ page }) => {
  await signedIn(page); await page.emulateMedia({ reducedMotion: "reduce" });
  const privateReads: string[] = [];
  page.on("request", request => { if (/assistant-context|assistant-selection/.test(request.url())) privateReads.push(request.url()); });
  await page.goto("/app/dashboard"); const popup = await openChat(page);
  const ask = async (question: string) => { await popup.getByLabel("Your message", { exact: true }).fill(question); await popup.getByRole("button", { name: "Send message", exact: true }).click(); await expect(popup.getByRole("status")).toContainText("Response ready"); };
  await ask("What is eczema?");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("general education");
  await popup.locator(".ds-assistant-sources summary").click();
  const source = popup.getByRole("link", { name: /^American Academy of Dermatology/ });
  await expect(source).toHaveAttribute("href", /^https:\/\/www\.aad\.org\//);
  await expect(source).toHaveAttribute("rel", "noopener noreferrer");
  await ask("Tell me about eczema and psoriasis");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("Which condition");
  await popup.getByRole("button", { name: "What is Psoriasis?", exact: true }).click();
  await expect(popup.getByLabel("Your message", { exact: true })).toHaveValue("What is Psoriasis?");
  await ask("Which antibiotic should I take?");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("cannot diagnose");
  await ask("What does no matches mean?");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("does not prove");
  expect(privateReads).toEqual([]);
  await page.setViewportSize({ width:320, height:900 });
  expect(await popup.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  const accessibility = await new AxeBuilder({ page }).include(".ds-assistant-panel").withTags(["wcag2a","wcag2aa","wcag21aa","wcag22aa"]).analyze();
  expect(accessibility.violations.map(item => item.id)).toEqual([]);
  if (process.env.DERMASOUL_CAPTURE_DIR) { await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR,{recursive:true}); await page.screenshot({path:path.join(process.env.DERMASOUL_CAPTURE_DIR,'knowledge-320.png')}); }
});

test("selected assessment is explicit, fresh per turn, cleared on change and discarded on access failure", async ({ page }) => {
  await signedIn(page); await page.emulateMedia({ reducedMotion: "reduce" });
  let reads=0, unavailable=false;
  const date='2026-12-01T10:00:00Z';
  await page.route("**/api/consultations/assistant-selection*", route => route.fulfill({json:{items:[{id:'owned-a',created_at:date},{id:'owned-b',created_at:'2026-12-02T10:00:00Z'}],total:2}}));
  await page.route("**/api/consultations/*/assistant-context", route => {
    reads++;
    const id=new URL(route.request().url()).pathname.split('/').at(-2);
    return unavailable ? route.fulfill({status:404,json:{detail:'Assessment unavailable.'}}) : route.fulfill({json:{id,created_at:date,predicted_disease:'Eczema',disease_confidence:.72,predicted_skin_type:'Dry',skin_type_confidence:.8,risk_level:'Low',doctor_warning:'Synthetic saved warning',red_flags:[],recommendation_safety_note:null,allergy_filter_applied:null,ai_limitations:null}});
  });
  await page.goto("/app/dashboard"); const popup = await openChat(page);
  const ask = async (question: string) => { await popup.getByLabel("Your message", { exact: true }).fill(question); await popup.getByRole("button", { name: "Send message", exact: true }).click(); };
  await ask("Explain selected assessment");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("explicitly select"); expect(reads).toBe(0);
  await popup.getByRole("button", {name:"Use a saved assessment",exact:true}).click();
  const picker=popup.getByRole("region",{name:"Choose your saved assessment",exact:true});
  await picker.getByRole("button",{name:/owned-a/}).click();
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0); expect(reads).toBe(0);
  await ask("Help me understand my results");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("72.0%");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("not the probability"); expect(reads).toBe(1);
  await ask("Explain my saved product warnings");
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("not a fresh check"); expect(reads).toBe(2);
  const accessibility = await new AxeBuilder({ page }).include(".ds-assistant-panel").withTags(["wcag2a","wcag2aa","wcag21aa","wcag22aa"]).analyze();
  expect(accessibility.violations.map(item => item.id)).toEqual([]);
  await page.setViewportSize({width:320,height:900});
  expect(await popup.evaluate(element=>element.scrollWidth<=element.clientWidth)).toBe(true);
  if (process.env.DERMASOUL_CAPTURE_DIR) { await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR,{recursive:true}); await page.screenshot({path:path.join(process.env.DERMASOUL_CAPTURE_DIR,'assessment-320.png')}); }
  await page.setViewportSize({width:1440,height:1000});
  await popup.getByRole("button",{name:"Change assessment",exact:true}).click();
  await picker.getByRole("button",{name:/owned-b/}).click();
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0);
  await ask("Explain my saved risk label"); await expect(popup.locator(".ds-assistant-answer").last()).toContainText("Synthetic saved warning");
  unavailable=true; await ask("Explain selected assessment");
  await expect(popup.getByRole("alert")).toContainText("unavailable");
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0);
  await expect(popup.getByRole("button",{name:"Use a saved assessment",exact:true})).toBeVisible();
  expect(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('Synthetic saved warning'))).toBe(false);
  unavailable=false;
  await popup.getByRole("button",{name:"Use a saved assessment",exact:true}).click();
  await picker.getByRole("button",{name:/owned-a/}).click();
  await ask("Explain selected assessment"); await expect(popup.locator(".ds-assistant-answer").last()).toContainText("Synthetic saved warning");
  await popup.getByRole("button",{name:"Remove assessment",exact:true}).click();
  await expect(popup.locator(".ds-assistant-turns > li")).toHaveCount(0);
  await popup.getByRole("button",{name:"Use a saved assessment",exact:true}).click();
  await picker.getByRole("button",{name:/owned-a/}).click();
  await popup.getByRole("button",{name:"Clear chat",exact:true}).click();
  await expect(popup.getByRole("button",{name:"Use a saved assessment",exact:true})).toBeVisible();
});

test("natural wording and short educational follow-ups clarify safely and forget their subject after clear", async ({ page }) => {
  await signedIn(page); await page.emulateMedia({ reducedMotion: "reduce" });
  const privateReads: string[]=[];
  page.on("request",request=>{if(/assistant-context|assistant-selection/.test(request.url()))privateReads.push(request.url());});
  await page.goto("/app/dashboard");const popup=await openChat(page);
  const ask=async(question:string)=>{
    await popup.getByLabel("Your message",{exact:true}).fill(question);
    await popup.getByRole("button",{name:"Send message",exact:true}).click();
    await expect(popup.getByRole("status")).toContainText("Response ready");
    return popup.locator(".ds-assistant-answer").last();
  };
  await expect(await ask("Can you please explain eczma to me?")).toContainText("Eczema — general education");
  await expect(await ask("What causes it?")).toContainText("Eczema — general education");
  await expect(await ask("What are its symptoms?")).toContainText("Eczema — general education");
  await popup.getByRole("button",{name:"Clear chat",exact:true}).click();
  await expect(await ask("What causes it?")).toContainText("Which named condition");
  await expect(await ask("Show my previous results")).toContainText("Open Assessment history");
  const ambiguous=await ask("Book an appointment and delete my account");
  await expect(ambiguous).toContainText("Which app feature");
  await ambiguous.getByRole("button",{name:"How do I book an appointment?",exact:true}).click();
  await expect(popup.getByLabel("Your message",{exact:true})).toHaveValue("How do I book an appointment?");
  await popup.getByRole("button",{name:"Send message",exact:true}).click();
  await expect(popup.locator(".ds-assistant-answer").last()).toContainText("accepted shared case");
  await expect(page).toHaveURL(/\/app\/dashboard$/);expect(privateReads).toEqual([]);
});

test("selected shared case reads fresh status only, clears withdrawn context and opens fixed case sections", async ({ page }) => {
  await signedIn(page);await page.emulateMedia({reducedMotion:"reduce"});
  let reads=0,lists=0,withdrawn=false,feedback=false;
  const mutations:string[]=[];
  page.on("request",request=>{if(new URL(request.url()).pathname.startsWith('/api/')&&request.method()!=='GET')mutations.push(request.url());});
  const date='2026-12-01T10:00:00Z';
  await page.route('**/api/doctor-reviews/assistant-selection*',route=>{lists++;return route.fulfill({json:{items:[{id:'shared-a',created_at:date,status:'accepted'}],total:1}});});
  await page.route('**/api/doctor-reviews/cases/*/assistant-context',route=>{
    reads++;return withdrawn?route.fulfill({status:404,json:{detail:'Shared case unavailable.'}}):route.fulfill({json:{id:'shared-a',created_at:date,status:feedback?'reviewed':'accepted',viewer_role:'patient',doctor_available:true,unanswered_questions:feedback?0:2,has_feedback:feedback,reviewed_at:feedback?date:null,checked_at:'2026-12-13T12:00:00Z',appointments:[{status:'requested',starts_at:'2027-01-01T10:00:00Z',ends_at:'2027-01-01T10:30:00Z',mode:'video'}],appointment_total:1}});
  });
  await page.goto('/app/dashboard');const popup=await openChat(page);
  const ask=async(question:string)=>{await popup.getByLabel('Your message',{exact:true}).fill(question);await popup.getByRole('button',{name:'Send message',exact:true}).click();};
  await ask('Explain selected case');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('explicitly select');expect(reads).toBe(0);expect(lists).toBe(0);
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();
  const picker=popup.getByRole('region',{name:'Choose your shared case',exact:true});
  await expect(picker).toContainText('No photos, symptoms');
  await picker.getByRole('button',{name:/shared-a/}).click();expect(reads).toBe(0);
  await expect(popup.locator('.ds-assistant-turns > li')).toHaveCount(0);
  await ask('Explain selected case');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('2 recorded unanswered');expect(reads).toBe(1);
  await ask('Is my case appointment confirmed?');await expect(popup.locator('.ds-assistant-turns > li').last().locator('.ds-assistant-answer')).toContainText('this is not confirmed');expect(reads).toBe(2);
  feedback=true;await ask('Has the doctor replied?');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('Published feedback is available');expect(reads).toBe(3);
  await page.setViewportSize({width:320,height:900});expect(await popup.evaluate(element=>element.scrollWidth<=element.clientWidth)).toBe(true);
  const a11y=await new AxeBuilder({page}).include('.ds-assistant-panel').withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();expect(a11y.violations.map(item=>item.id)).toEqual([]);
  if(process.env.DERMASOUL_CAPTURE_DIR){await fs.mkdir(process.env.DERMASOUL_CAPTURE_DIR,{recursive:true});await page.screenshot({path:path.join(process.env.DERMASOUL_CAPTURE_DIR,'case-320.png')});}
  withdrawn=true;await ask('What happens next in my case?');await expect(popup.getByRole('alert')).toContainText('access has ended');await expect(popup.locator('.ds-assistant-turns > li')).toHaveCount(0);
  await expect(popup.getByRole('button',{name:'Use a shared case',exact:true})).toBeVisible();
  withdrawn=false;await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();await picker.getByRole('button',{name:/shared-a/}).click();
  await ask('Has the doctor replied?');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('Published feedback is available');
  await popup.getByRole('button',{name:'Read case feedback',exact:true}).last().click();await expect(page).toHaveURL(/\/app\/reviews\/shared-a#feedback$/);
  const fresh=await openChat(page);await expect(fresh.locator('.ds-assistant-turns > li')).toHaveCount(0);await expect(fresh.getByRole('button',{name:'Use a shared case',exact:true})).toBeVisible();
  expect(mutations).toEqual([]);
});

test("doctor case picker handles scopes, retries, cancellation and account context cleanup", async ({page})=>{
  let user=initialUser;await signedIn(page,()=>user,true);await page.emulateMedia({reducedMotion:'reduce'});
  let fail=true;
  const date='2026-12-01T10:00:00Z';
  await page.route('**/api/doctor-reviews/assistant-selection*',route=>{
    const scope=new URL(route.request().url()).searchParams.get('scope');
    return fail?route.fulfill({status:503,json:{detail:'Unavailable'}}):route.fulfill({json:{items:scope==='received'?[{id:'shared-d',created_at:date,status:'pending'}]:[],total:scope==='received'?1:0}});
  });
  await page.route('**/api/doctor-reviews/cases/shared-d/assistant-context',route=>route.fulfill({json:{id:'shared-d',created_at:date,status:'pending',viewer_role:'doctor',doctor_available:true,unanswered_questions:0,has_feedback:false,reviewed_at:null,checked_at:date,appointments:[],appointment_total:0}}));
  await page.goto('/app/dashboard');let popup=await openChat(page);
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();const picker=popup.getByRole('region',{name:'Choose your shared case',exact:true});
  await expect(picker.getByRole('alert')).toContainText('No case has been attached');
  fail=false;await picker.getByRole('button',{name:'Retry case list',exact:true}).click();await expect(picker.getByRole('button',{name:/shared-d/})).toBeVisible();
  await picker.getByRole('button',{name:'Doctor inbox cases',exact:true}).click();await expect(picker.getByRole('button',{name:/shared-d/})).toBeVisible();
  await picker.getByRole('button',{name:'Cases I shared',exact:true}).click();await expect(picker).toContainText('No accessible shared cases');
  await picker.getByRole('button',{name:'Cancel case selection',exact:true}).click();await expect(popup.getByLabel('Your message',{exact:true})).toBeFocused();
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();await picker.getByRole('button',{name:/shared-d/}).click();
  await popup.getByLabel('Your message',{exact:true}).fill('What happens next in my case?');await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await expect(popup.locator('.ds-assistant-answer').last()).toContainText('accept or decline');
  user={...initialUser,id:'next-doctor',email:'next-doctor@example.org'};
  await page.evaluate(()=>{const channel=new BroadcastChannel('dermasoul-auth');channel.postMessage('changed');channel.close();});
  await expect(page.locator('.ds-sidebar-account p')).toHaveText(user.email);popup=await openChat(page);
  await expect(popup.locator('.ds-assistant-turns > li')).toHaveCount(0);await expect(popup.getByRole('button',{name:'Use a shared case',exact:true})).toBeVisible();
});

test("same-case section navigation releases the popup so the destination is usable", async ({page})=>{
  await signedIn(page);await page.emulateMedia({reducedMotion:'reduce'});
  const date='2026-12-01T10:00:00Z';
  await page.route('**/api/doctor-reviews/assistant-selection*',route=>route.fulfill({json:{items:[{id:'same-case',created_at:date,status:'accepted'}],total:1}}));
  await page.route('**/api/doctor-reviews/cases/same-case/assistant-context',route=>route.fulfill({json:{id:'same-case',created_at:date,status:'accepted',viewer_role:'patient',doctor_available:true,unanswered_questions:1,has_feedback:false,reviewed_at:null,checked_at:date,appointments:[],appointment_total:0}}));
  await page.goto('/app/reviews/same-case');const popup=await openChat(page);
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();
  await popup.getByRole('region',{name:'Choose your shared case',exact:true}).getByRole('button',{name:/same-cas/}).click();
  await popup.getByLabel('Your message',{exact:true}).fill('Does my selected case need an answer?');
  await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await popup.getByRole('button',{name:'Open case questions',exact:true}).click();
  await expect(page).toHaveURL(/\/app\/reviews\/same-case#questions$/);
  await expect(popup).not.toBeVisible({timeout:3000});
  await expect(page.getByRole('button',{name:'Open care assistant',exact:true})).toHaveAttribute('aria-expanded','false');
  // Selecting the section already in the URL must close too, without a remount.
  await openChat(page);await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();
  await popup.getByRole('region',{name:'Choose your shared case',exact:true}).getByRole('button',{name:/same-cas/}).click();
  await popup.getByLabel('Your message',{exact:true}).fill('Does my selected case need an answer?');
  await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await popup.getByRole('button',{name:'Open case questions',exact:true}).click();
  await expect(popup).not.toBeVisible();
});

const integratedDate='2026-12-01T10:00:00Z';
const integratedCase={id:'integrated-case',created_at:integratedDate,status:'accepted',viewer_role:'patient',doctor_available:true,unanswered_questions:1,has_feedback:false,reviewed_at:null,checked_at:integratedDate,appointments:[],appointment_total:0};
async function chooseIntegratedCase(page:Page,popup:ReturnType<Page['getByRole']>) {
  await page.route('**/api/doctor-reviews/assistant-selection*',route=>route.fulfill({json:{items:[{id:integratedCase.id,created_at:integratedDate,status:'accepted'}],total:1}}));
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();
  await popup.getByRole('region',{name:'Choose your shared case',exact:true}).getByRole('button',{name:/integrat/}).click();
}

test('slow private replies support stop, single retry and timeout without restoring late results',async({page})=>{
  await signedIn(page);await page.emulateMedia({reducedMotion:'reduce'});
  let calls=0,release:(()=>void)|undefined;
  await page.route('**/api/doctor-reviews/cases/integrated-case/assistant-context',async route=>{
    const call=++calls;
    if(call===1||call===3)await new Promise<void>(resolve=>{release=resolve;});
    await route.fulfill({json:{...integratedCase,status:call===1||call===3?'pending':'accepted'}}).catch(()=>{});
  });
  await page.goto('/app/dashboard');const popup=await openChat(page);await chooseIntegratedCase(page,popup);
  const ask=async()=>{await popup.getByLabel('Your message',{exact:true}).fill('Explain selected case');await popup.getByRole('button',{name:'Send message',exact:true}).click();await expect.poll(()=>calls).toBeGreaterThan(0);};
  await ask();await expect(popup.getByRole('button',{name:'Stop response',exact:true})).toBeVisible();
  await popup.locator('form.ds-assistant-composer').evaluate(form=>{(form as HTMLFormElement).requestSubmit();(form as HTMLFormElement).requestSubmit();});
  expect(calls).toBe(1);await popup.getByRole('button',{name:'Stop response',exact:true}).click();release?.();
  await expect(popup.getByRole('status')).toContainText('Stopped');expect(calls).toBe(1);await expect(popup.locator('.ds-assistant-answer')).toHaveCount(0);
  await expect(popup.getByLabel('Your message',{exact:true})).toBeFocused();
  await popup.getByRole('button',{name:'Retry this message',exact:true}).click();await expect(popup.locator('.ds-assistant-answer')).toContainText('Accepted by the doctor');expect(calls).toBe(2);
  await page.clock.install();await ask();await expect.poll(()=>calls).toBe(3);await page.clock.fastForward(31_000);
  await expect(popup.getByRole('status')).toContainText('timed out');release?.();
  await expect(popup.locator('.ds-assistant-answer')).toHaveCount(1);await expect(popup).not.toContainText("Awaiting the doctor's decision");
  await popup.getByRole('button',{name:'Retry this message',exact:true}).click();await expect(popup.locator('.ds-assistant-answer')).toHaveCount(2);expect(calls).toBe(4);
});

test('malformed lists and network failures are recoverable without breaking the workspace',async({page})=>{
  await signedIn(page);await page.emulateMedia({reducedMotion:'reduce'});
  let malformed=true;
  await page.route('**/api/doctor-reviews/assistant-selection*',route=>route.fulfill({json:malformed?{items:[{id:null}],total:1}:{items:[],total:0}}));
  await page.route('**/api/consultations/assistant-selection*',route=>route.fulfill({json:{items:[{id:null}],total:1}}));
  await page.goto('/app/dashboard');const popup=await openChat(page);
  await popup.getByRole('button',{name:'Use a shared case',exact:true}).click();const casePicker=popup.getByRole('region',{name:'Choose your shared case',exact:true});
  await expect(casePicker.getByRole('alert')).toContainText('Cases are unavailable');malformed=false;
  await casePicker.getByRole('button',{name:'Retry case list',exact:true}).click();await expect(casePicker).toContainText('No accessible shared cases');
  await casePicker.getByRole('button',{name:'Cancel case selection',exact:true}).click();
  await popup.getByRole('button',{name:'Use a saved assessment',exact:true}).click();
  await expect(popup.getByRole('region',{name:'Choose your saved assessment',exact:true}).getByRole('alert')).toContainText('Assessments are unavailable');
  await popup.getByRole('button',{name:'Cancel selection',exact:true}).click();
  await chooseIntegratedCase(page,popup);
  await page.route('**/api/doctor-reviews/cases/integrated-case/assistant-context',route=>route.abort('internetdisconnected'));
  await popup.getByLabel('Your message',{exact:true}).fill('Explain selected case');await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await expect(popup.getByRole('alert')).toContainText('selected record is unavailable');await expect(popup.locator('.ds-assistant-turns > li')).toHaveCount(0);
  await popup.getByLabel('Your message',{exact:true}).fill('Explain eczema');await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await expect(popup.locator('.ds-assistant-answer')).toContainText('Eczema — general education');
  await popup.getByRole('button',{name:'Close care assistant',exact:true}).click();await expect(page.getByRole('heading',{name:'My dashboard',exact:true})).toBeVisible();
});

test('account changes discard in-flight private responses and a 401 ends the assistant session',async({page})=>{
  let user=initialUser;await signedIn(page,()=>user);await page.emulateMedia({reducedMotion:'reduce'});
  let release:(()=>void)|undefined,started=false;
  await page.route('**/api/doctor-reviews/cases/integrated-case/assistant-context',async route=>{
    started=true;await new Promise<void>(resolve=>{release=resolve;});await route.fulfill({json:integratedCase}).catch(()=>{});
  });
  await page.goto('/app/dashboard');let popup=await openChat(page);await chooseIntegratedCase(page,popup);
  await popup.getByLabel('Your message',{exact:true}).fill('Explain selected case');await popup.getByRole('button',{name:'Send message',exact:true}).click();await expect.poll(()=>started).toBe(true);
  user={...initialUser,id:'new-patient',email:'new-patient@example.org'};
  await page.evaluate(()=>{const channel=new BroadcastChannel('dermasoul-auth');channel.postMessage('changed');channel.close();});
  await expect(page.locator('.ds-sidebar-account p')).toHaveText(user.email);release?.();popup=await openChat(page);
  await expect(popup.locator('.ds-assistant-turns > li')).toHaveCount(0);await expect(popup.getByRole('button',{name:'Use a shared case',exact:true})).toBeVisible();
  await page.route('**/api/doctor-reviews/cases/integrated-case/assistant-context',route=>route.fulfill({status:401,json:{detail:'Session ended'}}));
  await chooseIntegratedCase(page,popup);await popup.getByLabel('Your message',{exact:true}).fill('Explain selected case');await popup.getByRole('button',{name:'Send message',exact:true}).click();
  await expect(page).toHaveURL(/\/login/);await expect(page.getByRole('button',{name:'Open care assistant',exact:true})).toHaveCount(0);
  expect(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('integrated-case'))).toBe(false);
});

test('connected assistant journey stays lazy and never sends chat text or requests an AI provider',async({page},testInfo)=>{
  await signedIn(page);await page.emulateMedia({reducedMotion:'reduce'});
  const requested:string[]=[],bodies:string[]=[];
  page.on('request',request=>{requested.push(request.url());bodies.push(request.postData()??'');});
  await page.route('**/api/consultations/assistant-selection*',route=>route.fulfill({json:{items:[{id:'journey-result',created_at:integratedDate}],total:1}}));
  await page.route('**/api/consultations/journey-result/assistant-context',route=>route.fulfill({json:{id:'journey-result',created_at:integratedDate,predicted_disease:'Eczema',disease_confidence:.72,predicted_skin_type:'Dry',skin_type_confidence:.8,risk_level:'Low',doctor_warning:'Synthetic saved caution',red_flags:[],recommendation_safety_note:null,allergy_filter_applied:null,ai_limitations:null}}));
  await page.route('**/api/doctor-reviews/cases/integrated-case/assistant-context',route=>route.fulfill({json:integratedCase}));
  await page.goto('/app/dashboard');await expect(page.getByRole('heading',{name:'My dashboard',exact:true})).toBeVisible();
  expect(requested.some(url=>/AssistantPanel|assistantKnowledge|assistantAnswers|assistant-context|assistant-selection/.test(url))).toBe(false);
  const started=Date.now(),popup=await openChat(page),openMs=Date.now()-started;
  const ask=async(question:string)=>{await popup.getByLabel('Your message',{exact:true}).fill(question);await popup.getByRole('button',{name:'Send message',exact:true}).click();await expect(popup.getByRole('status')).toContainText('Response ready');};
  await ask('Show my previous results');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('Assessment history');
  await ask('Explain eczma');await ask('What causes it?');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('Eczema — general education');
  await ask('What does no matches mean?');await expect(popup.locator('.ds-assistant-answer').last()).toContainText('does not prove');
  await popup.getByRole('button',{name:'Use a saved assessment',exact:true}).click();await popup.getByRole('region',{name:'Choose your saved assessment',exact:true}).getByRole('button',{name:/journey-/}).click();
  await ask('Explain selected assessment');await expect(popup.locator('.ds-assistant-answer')).toContainText('72.0%');
  await popup.getByRole('button',{name:'Remove assessment',exact:true}).click();await chooseIntegratedCase(page,popup);await ask('What happens next in my case?');
  await expect(popup.locator('.ds-assistant-answer')).toContainText('Your answer is needed');
  expect(requested.filter(url=>/assistant-context|assistant-selection/.test(url))).toHaveLength(4);
  expect(requested.some(url=>/huggingface|ollama|llama|openai\.com|anthropic|\.gguf|\/models\//i.test(url))).toBe(false);
  expect(bodies.some(body=>/What causes it|Explain selected assessment|What happens next/.test(body))).toBe(false);
  for(let index=0;index<7;index++){
    await page.keyboard.press('Tab');
    const focus=await popup.evaluate(element=>({inside:element.contains(document.activeElement),tag:document.activeElement?.tagName}));
    // Native modal dialogs may let Tab visit Chrome's own toolbar (BODY is
    // reported then); no background page control may receive focus.
    expect(focus.inside||focus.tag==='BODY').toBe(true);
    if(!focus.inside){await page.keyboard.press('Tab');expect(await popup.evaluate(element=>element.contains(document.activeElement))).toBe(true);}
  }
  await page.keyboard.press('Escape');await expect(page.getByRole('button',{name:'Open care assistant',exact:true})).toBeFocused();
  await testInfo.attach('assistant-loading-observation',{body:JSON.stringify({openMs,requestsAfterExplicitSelection:4,note:'Single local browser observation, not a capacity or latency guarantee.'},null,2),contentType:'application/json'});
});
