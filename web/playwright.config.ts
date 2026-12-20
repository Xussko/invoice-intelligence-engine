import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./spec",
  testMatch: "**/*.spec.ts",
  timeout: 60000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:3000",
    viewport: { width: 1440, height: 960 },
    reducedMotion: "reduce",
    video: "on",
  },
});
