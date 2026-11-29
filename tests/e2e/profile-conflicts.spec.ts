import playwright from "../../frontend/node_modules/@playwright/test/index.js";
import type { Page } from "../../frontend/node_modules/@playwright/test/index.js";
const {test,expect}=playwright;
async function login(page:Page) {
  await page.goto("/login");
  await page.getByLabel("Email",{exact:true}).fill("patient@example.org");
  await page.getByLabel("Password",{exact:true}).fill("IsolatedTest123!");
  await page.getByRole("button",{name:"Sign in securely"}).click();
  await expect(page).toHaveURL(/\/app\//);
  await page.goto("/app/profile");
  await expect(page.getByRole("button",{name:"Save profile",exact:true})).toBeVisible();
}
test("two profile tabs preserve the newer allergy, keep the stale draft, and recover deliberately",async({page,context})=>{
  await login(page);
  const other=await context.newPage();
  await other.goto("/app/profile");
  await expect(other.getByRole("button",{name:"Save profile",exact:true})).toBeVisible();
  await page.getByRole("textbox",{name:"Known allergies",exact:true}).fill("Synthetic newer allergy");
  await page.getByRole("button",{name:"Save profile",exact:true}).click();
  await expect(page.getByText("Profile updated.",{exact:true})).toBeVisible();
  await other.getByLabel("Phone",{exact:true}).fill("5550101");
  await other.getByRole("button",{name:"Save profile",exact:true}).click();
  await expect(other.getByRole("alert")).toContainText("Your unsaved edits are still here");
  await expect(other.getByLabel("Phone",{exact:true})).toHaveValue("5550101");
  await expect(other.getByRole("button",{name:"Save profile",exact:true})).toBeDisabled();
  expect((await (await other.request.get("/api/profile/me")).json()).known_allergies).toBe("Synthetic newer allergy");
  other.once("dialog",dialog=>dialog.dismiss());
  await other.getByRole("button",{name:"Load latest profile",exact:true}).click();
  await expect(other.getByLabel("Phone",{exact:true})).toHaveValue("5550101");
  other.once("dialog",dialog=>dialog.accept());
  await Promise.all([
    other.waitForResponse(response=>response.url().endsWith("/api/profile/me") && response.request().method()==="GET"),
    other.getByRole("button",{name:"Load latest profile",exact:true}).click(),
  ]);
  await expect(other.locator("textarea")).toHaveCount(4);
  await expect(other.getByRole("textbox",{name:"Known allergies",exact:true})).toHaveValue("Synthetic newer allergy");
  await expect(other.getByRole("button",{name:"Save profile",exact:true})).toBeEnabled();
  await other.getByLabel("Phone",{exact:true}).fill("5550101");
  await other.getByRole("button",{name:"Save profile",exact:true}).click();
  await expect(other.getByText("Profile updated.",{exact:true})).toBeVisible();
  const final=await (await other.request.get("/api/profile/me")).json();
  expect(final.known_allergies).toBe("Synthetic newer allergy"); expect(final.phone).toBe("5550101");
  await other.close();
});
