import { defineConfig, devices } from '@playwright/test'

/** One end-to-end flow. Default: the in-browser synthetic demo on `vite preview`.
 *  E2E_BASE_URL=http://localhost:5173 runs the same flow against an already-running API-mode app (make serve). */
const external = process.env.E2E_BASE_URL
export default defineConfig({
  testDir: 'e2e',
  timeout: 60_000,
  use: { baseURL: external ?? 'http://localhost:4173', acceptDownloads: true },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1400, height: 860 } } }],
  webServer: external ? undefined : { command: 'npx vite preview --port 4173 --strictPort', port: 4173, reuseExistingServer: false, timeout: 60_000 },
})
