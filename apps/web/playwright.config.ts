import { defineConfig, devices } from "@playwright/test"

/** Runs against the whole stack: docker compose up -d --build --wait */
export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  forbidOnly: !!process.env.CI,
  use: {
    baseURL: process.env.E2E_URL ?? "http://localhost:8080",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: devices["Desktop Chrome"] }],
})
