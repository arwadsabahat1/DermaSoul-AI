import {test, expect, type Page, type Route} from "../../frontend/node_modules/@playwright/test/index.js";
import AxeBuilder from "../../frontend/node_modules/@axe-core/playwright/dist/index.js";

const stamp = "2026-11-27T09:00:00Z";
const assessment = {id:"audit-assessment", predicted_disease:"Eczema", predicted_skin_type:"Dry", disease_confidence:0.7,
  skin_type_confidence:0.7, risk_level:"Low", created_at:stamp, symptoms:"Synthetic symptoms only", red_flags:[],
  doctor_warning:"Educational assessment. Ask a qualified clinician for medical advice.", has_image:false};
const review = {id:"audit-case", consultation_id:assessment.id, dermatologist_id:"audit-doctor", doctor_name:"Dr Synthetic",
  patient_name:"Synthetic Patient", patient_message:"A synthetic review request", status:"in_review", is_patient:true,
  doctor_available:true, has_image:false, consented_at:stamp, reviewed_at:null, assessment:null, consultation:assessment};
type Handler=(route:Route, path:string)=>Promise<boolean|void>;
async function api(page:Page, custom?:Handler, doctor=false) {
  await page.route("**/api/**",async route=>{
    const path=new URL(route.request().url()).pathname;
    if(await custom?.(route,path)) return;
    const responses:Record<string,unknown>={
      "/api/auth/me":{id:"audit-patient",email:"synthetic@example.org",role:"user",is_active:true,email_verified:true,email_verification_required:false},
      "/api/auth/csrf":{csrf_token:"audit-csrf"},
      "/api/auth/options":{google_client_id:null},
      "/api/doctor-reviews/workspace":{doctor:doctor?{id:"audit-access",doctor_name:"Dr Synthetic",is_active:true,available:true}:null,unread_count:0},
      "/api/doctor-reviews/cases/audit-case":{...review,is_patient:!doctor},
      "/api/consultations/audit-assessment":assessment,
      "/api/doctor-reviews/patient-dashboard":{unanswered_questions:0,new_feedback:0,active_review_count:0,attention:[],active_reviews:[],next_appointment:null},
      "/api/doctor-reviews/cases/audit-case/timeline":{items:[{id:"event",kind:"shared",occurred_at:stamp,scheduled_at:null}],total:1,unanswered_questions:1},
      "/api/doctor-reviews/cases/audit-case/questions":{items:[{id:"question",question:"When did the synthetic symptoms begin?",answer:null,created_at:stamp,answered_at:null}],total:1},
      "/api/doctor-reviews/available":[], "/api/dermatologists":[], "/api/education":[],
    };
    await route.fulfill({json:responses[path]??{items:[],total:0}});
  });
}
async function layout(page:Page,width:number,height=844) {
  await page.setViewportSize({width,height});
  await expect(async()=>expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(0)).toPass();
}

test("batch4 populated case and assessment screens fit phones, tablets and landscape and pass mobile accessibility",async({page},info)=>{
  test.setTimeout(180000);
  await api(page);
  for(const route of ["/app/reviews/audit-case", "/app/consultations/audit-assessment", "/app/consultations/audit-assessment/faq"]) {
    await page.goto(route);
    await expect(page.getByRole("main").getByRole("heading",{level:1})).toBeVisible();
    await page.evaluate(()=>document.fonts.ready);
    for(const [width,height] of [[320,740],[390,844],[768,1024],[844,390],[1440,1000]]) await layout(page,width,height);
    await layout(page,390);
    const results=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21aa","wcag22aa"]).analyze();
    await info.attach(route.replaceAll("/","-")+"-axe.json",{body:JSON.stringify(results.violations),contentType:"application/json"});
    expect(results.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))}))).toEqual([]);
    await page.screenshot({path:info.outputPath(route.replaceAll("/","-")+"-mobile.png")});
  }
});

test("batch4 case answer failure announces the error and preserves a draft through refresh and motion changes",async({page})=>{
  await api(page,async(route,path)=>{
    if(path.endsWith("/questions/question/answer")) {await route.fulfill({status:503,json:{detail:"Synthetic temporary outage. Please retry."}});return true;}
  });
  await page.goto("/app/reviews/audit-case#questions");
  const answer=page.getByRole("textbox",{name:"Your answer",exact:true});
  await answer.fill("Synthetic draft must survive the temporary failure.");
  await page.getByRole("button",{name:"Share answer",exact:true}).click();
  await expect(page.getByRole("alert").filter({hasText:"Synthetic temporary outage"})).toBeVisible();
  await expect(answer).toHaveValue("Synthetic draft must survive the temporary failure.");
  await page.getByRole("button",{name:"Refresh timeline",exact:true}).click();
  await page.emulateMedia({reducedMotion:"no-preference"});
  await layout(page,320); await page.emulateMedia({reducedMotion:"reduce"});
  await expect(answer).toHaveValue("Synthetic draft must survive the temporary failure.");
  await expect(page.getByRole("button",{name:"Share answer",exact:true})).toBeEnabled();
});

test("batch4 dashboard errors recover and empty states stay truthful",async({page})=>{
  let fail=true;
  await api(page,async(route,path)=>{
    if(fail && path==="/api/doctor-reviews/patient-dashboard") {await route.fulfill({status:503,json:{detail:"Synthetic dashboard unavailable"}});return true;}
  });
  await page.goto("/app/dashboard");
  await expect(page.getByText("Synthetic dashboard unavailable",{exact:false})).toBeVisible();
  fail=false;
  await page.getByRole("button",{name:/Try again/}).click();
  await expect(page.getByText("Synthetic dashboard unavailable",{exact:false})).toHaveCount(0);
  await expect(page.getByRole("heading",{name:"Needs your attention"})).toBeVisible();
  await expect(page.getByRole("link",{name:"Start a new analysis",exact:true}).first()).toBeVisible();
});

test("batch4 keyboard case links move focus to their destination",async({page})=>{
  await api(page);
  await page.goto("/app/reviews/audit-case");
  const link=page.getByRole("navigation",{name:"Case sections"}).getByRole("link",{name:"Questions",exact:true});
  await link.focus(); await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#questions$/);
  await expect(page.locator("#questions")).toBeFocused();
  await expect(page.locator("#questions")).toBeInViewport();
});

test("batch4 doctor reply forms remain usable on a narrow screen",async({page},info)=>{
  await api(page,undefined,true); await layout(page,320);
  await page.goto("/app/reviews/audit-case");
  const reply=page.getByRole("textbox",{name:"Your assessment",exact:true});
  await expect(reply).toBeVisible();
  await reply.fill("Synthetic review draft retained while resizing.");
  await layout(page,844,390); await layout(page,390);
  await expect(reply).toHaveValue("Synthetic review draft retained while resizing.");
  const result=await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21aa","wcag22aa"]).analyze();
  expect(result.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)}))).toEqual([]);
  await page.screenshot({path:info.outputPath("doctor-reply-mobile.png")});
});

test("batch4 production mobile loading keeps graphics deferred and records bounded browser timings",async({page},info)=>{
  await page.addInitScript(()=>{
    (window as any).__audit={shifts:0,tasks:[],lcp:0};
    new PerformanceObserver(list=>{for(const e of list.getEntries() as any) if(!e.hadRecentInput)(window as any).__audit.shifts+=e.value;}).observe({type:"layout-shift",buffered:true});
    new PerformanceObserver(list=>{for(const e of list.getEntries())(window as any).__audit.tasks.push(e.duration);}).observe({type:"longtask",buffered:true});
    new PerformanceObserver(list=>{for(const e of list.getEntries())(window as any).__audit.lcp=e.startTime;}).observe({type:"largest-contentful-paint",buffered:true});
  });
  await api(page); await layout(page,390);
  const cdp=await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions",{offline:false,latency:40,downloadThroughput:2000000/8,uploadThroughput:1000000/8});
  await cdp.send("Emulation.setCPUThrottlingRate",{rate:4});
  await page.goto("/");
  await expect(page.getByRole("heading",{level:1})).toBeVisible();
  await page.waitForLoadState("networkidle");
  const metrics=await page.evaluate(()=>({...((window as any).__audit),navigation:(performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming).toJSON(),
    resources:performance.getEntriesByType("resource").map((e:any)=>({name:new URL(e.name).pathname,bytes:e.encodedBodySize,duration:e.duration}))}));
  await info.attach("mobile-performance.json",{body:JSON.stringify(metrics,null,2),contentType:"application/json"});
  expect(metrics.resources.some((r:any)=>/three[^/]*\.js/.test(r.name))).toBe(false);
  expect(metrics.shifts).toBeLessThanOrEqual(0.1);
  await page.getByRole("button",{name:"Open menu",exact:true}).click();
  await page.getByRole("navigation",{name:"Mobile navigation"}).getByRole("link",{name:"Your dashboard",exact:true}).click();
  await expect(page.getByRole("heading",{name:"My dashboard",exact:true})).toBeVisible();
  await cdp.detach();
});

test("batch4 a slow page chunk announces loading and stays still with reduced motion",async({page})=>{
  await page.emulateMedia({reducedMotion:"reduce"});
  await api(page);
  let release!:()=>void;
  const held=new Promise<void>(resolve=>{release=resolve;});
  await page.route(/\/(?:assets\/AboutPage-[^/]+\.js|src\/pages\/AboutPage\.tsx)(?:\?.*)?$/,async route=>{await held;await route.continue();});
  try {
    await page.goto("/about",{waitUntil:"domcontentloaded"});
    const loader=page.getByRole("status").filter({hasText:"Preparing your space"});
    await expect(loader).toBeVisible();
    const spinner=loader.locator("[aria-hidden='true']").first();
    await expect(spinner).toHaveCSS("transform","none");
    const result=await new AxeBuilder({page}).include("[role='status']").withTags(["wcag2a","wcag2aa"]).analyze();
    expect(result.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)}))).toEqual([]);
    release();
    await expect(page.getByRole("heading",{level:1})).toBeVisible();
    await expect(loader).toHaveCount(0);
  } finally {release();}
});
