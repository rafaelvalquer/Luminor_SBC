import { expect, test } from "@playwright/test";

test("abre o preview estático em português sem depender da API", async ({ page }) => {
  const apiRequests: string[] = [];
  await page.route("**/api/**", (route) => {
    apiRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto("/");
  await expect(page).toHaveTitle("Luminor SBC Console 2.0");
  await expect(page.locator("html")).toHaveAttribute("lang", "pt-BR");
  await expect(page.getByRole("main")).toBeVisible();
  expect(apiRequests).toEqual([]);
});
