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

/** A made-up year for testing: a warm wave each day and season, and a simple sun. It isn't any real place's weather. */
export function madeUpYear(): string {
  const rows = Array.from({ length: 8760 }, (_, n) => {
    const at = new Date(Date.UTC(2025, 0, 1, n))
    const hour = at.getUTCHours()
    const summer = Math.cos(((n / 24 - 160) / 365) * 2 * Math.PI)
    const air = 25 + 9 * summer + 5 * Math.cos(((hour - 15) / 24) * 2 * Math.PI)
    const sun = Math.max(0, Math.sin(((hour + 0.5 - 6) / 12) * Math.PI))
    const row = [2025, at.getUTCMonth() + 1, at.getUTCDate(), hour + 1, 0, "made-up", air.toFixed(1), (air - 8).toFixed(1), 60, 100000,
      0, 0, 380, Math.round(700 * sun), Math.round(600 * sun), Math.round(150 * sun), 0, 0, 0, 0, 180, 2, 3, 3, 10, 10000, 9, 999999999, 0, 0.1, 0, 88, 0.2, 0, 0] // prettier-ignore
    return row.join(",")
  })
  const head = ["LOCATION,Made-up place,-,IND,Made-up for testing,000000,25.617,85.143,5.0,50.0", "DESIGN CONDITIONS,0", "TYPICAL/EXTREME PERIODS,0", "GROUND TEMPERATURES,0",
    "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0", "COMMENTS 1,Made-up weather for testing", "COMMENTS 2,", "DATA PERIODS,1,1,Data,Wednesday,1/1,12/31"] // prettier-ignore
  return [...head, ...rows].join("\n")
}

/** Opens the studio with this design on a plot, and made-up weather among the project's files. */
export async function openDesign(page: Page, scene: object) {
  await newProject(page)
  const project = projectId(page)
  await api(page, "PUT", `/projects/${project}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const design = await api<{ id: string; scene: { origin: object } }>(page, "POST", `/projects/${project}/designs`, { name: "Option A" })
  await api(page, "PUT", `/projects/${project}/designs/${design.id}`, { scene: { ...scene, origin: design.scene.origin }, base_revision: 1, note: "" })
  await page.evaluate(async ([id, text]) => {
    const form = new FormData()
    form.append("file", new File([text!], "made-up.epw", { type: "text/plain" }))
    const sent = await fetch(`/api/v1/projects/${id}/files`, { method: "POST", body: form })
    if (!sent.ok) throw new Error(await sent.text())
  }, [project, madeUpYear()])
  await page.goto(new URL(page.url()).pathname.split("/projects/")[0] + `/projects/${project}/designs/${design.id}`)
}
