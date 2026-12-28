import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";

const executablePath = process.env.PLAYWRIGHT_CHROME_EXECUTABLE;
const baseURL = "http://127.0.0.1:4281";
const cwd = fileURLToPath(new URL("../", import.meta.url));

export default defineConfig({
  testDir: "./tests",
  outputDir: "./test-results",
  workers: 1,
  use: { baseURL, launchOptions: executablePath ? { executablePath } : undefined },
  webServer: [
    { cwd, command: "node node_modules/vite/bin/vite.js preview --config console-v2/vite.config.js --port 4281", url: baseURL },
    { cwd, command: "node node_modules/vite/bin/vite.js --config console-v2/vite.config.js --port 4282",
      url: "http://127.0.0.1:4282/design.html" },
  ],
});
