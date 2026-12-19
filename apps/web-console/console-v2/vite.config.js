import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  base: "./",
  envDir: false,
  server: { host: "127.0.0.1", port: 4270, strictPort: true },
  preview: { host: "127.0.0.1", port: 4280, strictPort: true },
});
