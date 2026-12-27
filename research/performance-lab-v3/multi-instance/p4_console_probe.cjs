#!/usr/bin/env node
"use strict";

const { parseArgs } = require("node:util");
const { isAbsolute } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");

const origin = "http://127.0.0.1:8080";
const deadlineMs = 45_000;
let phase = "arguments";

function report(result) {
  process.stdout.write(`${JSON.stringify(result)}\n`);
}

async function readPassword() {
  phase = "credential_input";
  let password = "";
  process.stdin.setEncoding("utf8");
  for await (const chunk of process.stdin) {
    password += chunk;
    if (password.length > 514) throw new Error();
  }
  password = password.replace(/\r?\n$/, "");
  if (!password || password.length > 512 || /[\r\n\0]/.test(password)) throw new Error();
  return password;
}

function responseFor(page, path, method) {
  return page.waitForResponse((response) => response.url() === origin + path &&
    response.request().method() === method);
}

async function verify() {
  const { values } = parseArgs({ options: {
    chrome: { type: "string" },
    "expect-sessions": { type: "string", default: "4" },
    "minimum-sessions": { type: "boolean" },
    "wait-for-baseline": { type: "boolean" },
  } });
  const count = Number(values["expect-sessions"]);
  if (!values.chrome || !isAbsolute(values.chrome) || !/^(0|[1-9]\d*)$/.test(values["expect-sessions"]) ||
      !Number.isSafeInteger(count) || (values["wait-for-baseline"] && count === 0)) throw new Error();

  phase = "playwright";
  delete process.env.DEBUG;
  delete process.env.PWDEBUG;
  const { chromium } = require("playwright");
  let password = await readPassword();
  phase = "browser_launch";
  const browser = await chromium.launch({ executablePath: values.chrome, headless: true, timeout: 10_000 });
  try {
    const context = await browser.newContext({ locale: "pt-BR", serviceWorkers: "block", acceptDownloads: false });
    await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
      ? route.continue() : route.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(15_000);
    phase = "console_navigation";
    const document = await page.goto(`${origin}/`, { waitUntil: "domcontentloaded" });
    if (document?.status() !== 200 || page.url() !== `${origin}/`) throw new Error();

    phase = "admin_login";
    const username = page.getByLabel("Usuário", { exact: true });
    const signIn = page.getByRole("button", { name: "Entrar", exact: true });
    await username.fill("admin");
    async function login() {
      await page.getByLabel("Senha", { exact: true }).fill(password);
      const [response] = await Promise.all([responseFor(page, "/api/v1/auth/login", "POST"), signIn.click()]);
      return response.status();
    }
    let loginStatus = await login();
    if (loginStatus === 429) {
      await delay(1_000);
      loginStatus = await login();
    }
    password = "";
    if (loginStatus !== 200) throw new Error();
    await page.getByRole("heading", { name: "Visão geral", exact: true }).waitFor();

    const telemetry = page.getByRole("region", { name: "Telemetria de mídia", exact: true });
    const sessions = telemetry.getByText("Total de sessões no relay", { exact: true }).locator("..").locator("dd");
    const localeNumber = new Intl.NumberFormat("pt-BR");
    const observe = (expected) => sessions.and(page.getByText(localeNumber.format(expected), { exact: true })).waitFor();
    if (values["wait-for-baseline"]) {
      phase = "baseline_sample";
      await observe(0);
      report({ event: "ready", sessions: 0 });
    }
    phase = "live_sample";
    let observed = count;
    if (values["minimum-sessions"]) {
      const group = localeNumber.formatToParts(1000).find((part) => part.type === "group").value;
      const limit = Date.now() + 15_000;
      do {
        const value = (await sessions.innerText()).trim().replaceAll(group, "");
        observed = /^\d+$/.test(value) ? Number(value) : -1;
        if (observed >= count) break;
        await delay(200);
      } while (Date.now() < limit);
      if (observed < count) throw new Error();
    } else {
      await observe(count);
    }

    phase = "logout";
    const [logout] = await Promise.all([
      responseFor(page, "/api/v1/auth/logout", "POST"),
      page.getByRole("button", { name: "Sair", exact: true }).click(),
    ]);
    if (logout.status() !== 204) throw new Error();
    await page.getByText("Sessão encerrada.", { exact: true }).waitFor();
    await telemetry.waitFor({ state: "detached" });
    return { status: "PASS", login: true, telemetry: "live", sessions: observed, logout: true };
  } finally {
    await browser.close();
  }
}

const watchdog = setTimeout(() => {
  process.exitCode = 1;
  process.stdout.write(`${JSON.stringify({ status: "FAIL", phase, timeout: true })}\n`, () => process.exit(1));
}, deadlineMs);
verify().then(report).catch(() => {
  process.exitCode = 1;
  report({ status: "FAIL", phase });
}).finally(() => clearTimeout(watchdog));
