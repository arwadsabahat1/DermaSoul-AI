import {test,expect} from "../../frontend/node_modules/@playwright/test/index.js";

test("private API successes and denials carry no-store through the frontend proxy",async({page})=>{
  await page.goto("/login");
  await page.getByLabel("Email",{exact:true}).fill("patient@example.org");
  await page.getByLabel("Password",{exact:true}).fill("IsolatedTest123!");
  await page.getByRole("button",{name:"Sign in securely",exact:true}).click();
  await expect(page).toHaveURL(/\/app\//);
  for(const [url,status] of [["/api/profile/me",200],["/api/consultations?limit=5",200],["/api/doctor-reviews/workspace",200],["/api/admin/stats",403]] as const) {
    const response=await page.request.get(url);
    expect(response.status(),url).toBe(status);
    expect(response.headers()["cache-control"],url).toBe("private, no-store");
    expect(response.headers()["x-content-type-options"],url).toBe("nosniff");
  }
  const forged=await page.request.put("/api/profile/me",{data:{full_name:"Must not save without CSRF"}});
  expect(forged.status()).toBe(403);
  expect(forged.headers()["cache-control"]).toBe("private, no-store");
});
