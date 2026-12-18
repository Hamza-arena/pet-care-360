import { defineConfig } from "@playwright/test";


export default defineConfig({
  testDir: "./tests/browser",
  use: {
    baseURL: process.env.BASE_URL || "http://127.0.0.1:5000",
    launchOptions: {
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
    },
  },
});
