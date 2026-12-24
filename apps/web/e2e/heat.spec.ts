import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { api, newProject, PLOT, projectId, watchForProblems } from "./helpers"

const house = JSON.parse(readFileSync(new URL("../../../services/api/tests/data/house.json", import.meta.url), "utf8")) as { scene: object }

/** A made-up year for testing: a warm wave each day and season, and a simple sun. It isn't any real place's weather. */
function madeUpYear(): string {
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

test("the heat in every room is calculated for a year and shown hour by hour", async ({ page }) => {
  const problems = watchForProblems(page)
  await newProject(page)
  const project = projectId(page)
  await api(page, "PUT", `/projects/${project}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const design = await api<{ id: string; scene: { origin: object } }>(page, "POST", `/projects/${project}/designs`, { name: "Option A" })
  await api(page, "PUT", `/projects/${project}/designs/${design.id}`, { scene: { ...house.scene, origin: design.scene.origin }, base_revision: 1, note: "" })
  await page.evaluate(async ([id, text]) => {
    const form = new FormData()
    form.append("file", new File([text!], "made-up.epw", { type: "text/plain" }))
    const sent = await fetch(`/api/v1/projects/${id}/files`, { method: "POST", body: form })
    if (!sent.ok) throw new Error(await sent.text())
  }, [project, madeUpYear()])
  await page.goto(new URL(page.url()).pathname.split("/projects/")[0] + `/projects/${project}/designs/${design.id}`)

  await page.getByRole("button", { name: "Analyse" }).click()
  await page.getByLabel("Study").selectOption("Heat in rooms")
  await expect(page.getByRole("button", { name: "Calculate", exact: true })).toBeDisabled()
  await page.getByRole("button", { name: "Use it" }).click()
  await page.getByLabel("Date").fill("2026-06-10")
  await page.getByRole("button", { name: "Calculate", exact: true }).click()

  const legend = page.getByRole("figure", { name: "Operative temperature", exact: true })
  await expect(legend.getByText(/EnergyPlus 26\.2\.0/)).toBeVisible({ timeout: 40_000 })
  await expect(legend.getByText(/^10 Jun, 11:30 to 12:30, made-up\.epw/)).toBeVisible()
  const bedroom = page.getByRole("row", { name: /^Bedroom/ }).getByRole("cell")
  const now = async () => parseFloat(await bedroom.first().innerText())
  const noon = await now()
  expect(noon).toBeGreaterThan(20)
  expect(noon).toBeLessThan(55)
  await page.getByLabel("Time of day").fill("180") // three in the morning
  await expect(legend.getByText(/^10 Jun, 02:30 to 03:30/)).toBeVisible()
  expect(await now()).not.toBe(noon)

  const saving = page.waitForEvent("download")
  await page.getByRole("link", { name: "Download as CSV" }).click()
  const rows = readFileSync(await (await saving).path(), "utf8").trim().split("\n")
  expect(rows).toHaveLength(8761)
  expect(rows[0]).toContain("Bedroom, Ground floor: operative_temperature (°C)")
  expect(problems).toEqual([])
})
