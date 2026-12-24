import { expect, type Page } from "@playwright/test"

export const PASSWORD = "correct horse battery"
const BLANK = { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#e9eeee" } }] }

/** Tests never depend on, or load, other people's map servers. */
export async function offlineMap(page: Page) {
  await page.route(/openfreemap\.org|amazonaws\.com/, (route) =>
    route.request().url().includes("/styles/") ? route.fulfill({ json: BLANK }) : route.abort(),
  )
}

/** Collects console errors and page crashes, so a test can insist there were none. */
export function watchForProblems(page: Page): string[] {
  const problems: string[] = []
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) problems.push(m.text().slice(0, 300))
  })
  page.on("pageerror", (e) => problems.push(e.message))
  return problems
}

/** Registers someone new and opens their first project. */
export async function newProject(page: Page, name = "Riverside land") {
  await page.goto("/register")
  await page.getByLabel("Your name").fill("Asha")
  await page.getByLabel("Email").fill(`asha-${crypto.randomUUID()}@example.com`)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Create account" }).click()
  await page.getByRole("link", { name: "New building design" }).click()
  await page.getByLabel("Project name").fill(name)
  await page.getByRole("button", { name: "Create project" }).click()
  await expect(page.getByRole("heading", { name })).toBeVisible()
}

/** Calls the API as the person signed in on this page. */
export function api<T>(page: Page, method: string, path: string, body?: unknown): Promise<T> {
  return page.evaluate(
    async ([m, p, b]) => {
      const response = await fetch(`/api/v1${p}`, { method: m, headers: { "Content-Type": "application/json" }, body: b })
      if (!response.ok) throw new Error(`${m} ${p}: ${response.status} ${await response.text()}`)
      return (await response.json()) as never
    },
    [method, path, body === undefined ? undefined : JSON.stringify(body)] as const,
  )
}

export const PLOT = {
  type: "Polygon",
  coordinates: [[[85.143, 25.617], [85.1434, 25.617], [85.1434, 25.6173], [85.143, 25.6173], [85.143, 25.617]]],
}
export const projectId = (page: Page) => new URL(page.url()).pathname.split("/")[4]!
