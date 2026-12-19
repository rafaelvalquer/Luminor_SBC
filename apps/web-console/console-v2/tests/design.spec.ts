import { expect, test } from "@playwright/test";

const gallery = "http://127.0.0.1:4282/design.html";

test("tema acompanha o sistema e persiste apenas a escolha visual", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(gallery);
  const root = page.locator("#console-v2");
  await expect(root).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(root).toHaveAttribute("data-theme", "light");
  await page.getByLabel("Tema").selectOption("dark");
  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => Object.entries(localStorage))).toEqual([["luminor-console-v2-theme", "dark"]]);
  await page.getByLabel("Tema").selectOption("light");
  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "light");
  await page.getByLabel("Tema").selectOption("system");
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
});

test("controles por teclado, foco do diálogo e alvo do erro de validação", async ({ page }) => {
  await page.goto(gallery);
  const current = page.getByRole("tab", { name: "Atual" });
  const history = page.getByRole("tab", { name: "Histórico" });
  await current.focus();
  await page.keyboard.press("ArrowRight");
  await expect(history).toBeFocused();
  await expect(history).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tabpanel")).toContainText("Lacuna de observação");
  await page.keyboard.press("Home");
  await expect(current).toBeFocused();
  const trigger = page.getByRole("button", { name: "Reverter revisão" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancelar" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(page.getByLabel("Porta SIP")).toHaveAccessibleDescription("Informe uma porta entre 1 e 65535.");
});

test("contraste dos tokens em ambos os temas e fluxo em viewport estreito", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(gallery);
  for (const theme of ["dark", "light"]) {
    await page.getByLabel("Tema").selectOption(theme);
    const ratios = await page.locator("#console-v2").evaluate((element) => {
      const style = getComputedStyle(element);
      function luminance(token: string) {
        const hex = style.getPropertyValue(token).trim().slice(1);
        if (!/^(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(hex)) throw new Error(`Invalid color ${token}`);
        const color = hex.length === 3 ? Array.from(hex, (c) => c + c).join("") : hex;
        const components = [0, 2, 4].map((offset) => Number.parseInt(color.slice(offset, offset + 2), 16) / 255)
          .map((component) => component <= .04045 ? component / 12.92 : ((component + .055) / 1.055) ** 2.4);
        return components[0] * .2126 + components[1] * .7152 + components[2] * .0722;
      }
      return [["--ink", "--surface"], ["--muted", "--canvas"], ["--accent", "--surface"],
        ["--on-accent", "--accent-fill"], ...["success", "warning", "danger", "info"].map((tone) => [`--${tone}`, `--${tone}-surface`])]
        .map(([one, two]) => {
          const values = [luminance(one), luminance(two)];
          return (Math.max(...values) + .05) / (Math.min(...values) + .05);
        });
    });
    for (const ratio of ratios) expect(ratio).toBeGreaterThanOrEqual(4.5);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("mensagem SIP renderiza texto e mascara credenciais", async ({ page }) => {
  await page.goto(gallery);
  const message = page.getByLabel("Mensagem SIP");
  await expect(message).toContainText("Authorization: [oculto]");
  await expect(message).not.toContainText('amostra="ocultar"');
  await expect(message).toContainText("<script>exemplo</script>");
  await expect(message.locator("script")).toHaveCount(0);
});
