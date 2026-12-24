import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { api, newProject, PLOT, projectId, watchForProblems } from "./helpers"

const house = JSON.parse(readFileSync(new URL("../../../services/api/tests/data/house.json", import.meta.url), "utf8")) as { scene: object }

test("a room with walls and a window can be analysed for daylight", async ({ page }) => {
  const problems = watchForProblems(page)
  await newProject(page)
  const project = projectId(page)
  await api(page, "PUT", `/projects/${project}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const design = await api<{ id: string; scene: { origin: object } }>(page, "POST", `/projects/${project}/designs`, { name: "Option A" })
  await api(page, "PUT", `/projects/${project}/designs/${design.id}`, { scene: { ...house.scene, origin: design.scene.origin }, base_revision: 1, note: "" })
  await page.goto(new URL(page.url()).pathname.split("/projects/")[0] + `/projects/${project}/designs/${design.id}`)

  await page.getByRole("button", { name: "Analyse" }).click()
  await page.getByLabel("Study").selectOption("Daylight in rooms")
  await page.getByLabel("Date").fill("2026-12-21")
  await page.getByLabel("Time on 21 Dec 2026").fill("12:00")
  await page.getByLabel("Sky", { exact: true }).selectOption("Overcast, for the daylight factor")
  await page.getByRole("button", { name: "Calculate", exact: true }).click()

  const legend = page.getByRole("figure", { name: "Daylight" })
  await expect(legend.getByText("21 Dec 2026 at 12:00, overcast sky")).toBeVisible({ timeout: 60_000 })
  await expect(legend.getByText(/Radiance 6/)).toBeVisible()
  const lit = page.getByRole("row", { name: /^Living room/ }).getByRole("cell")
  const dark = page.getByRole("row", { name: /^Bedroom/ }).getByRole("cell")
  expect(Number((await lit.first().innerText()).replace(/\D/g, ""))).toBeGreaterThan(100)
  await expect(dark.first()).toHaveText("0 lx") // it has no window
  await expect(page.getByText("Bedroom has no window to the outside.")).toBeVisible()
  expect(problems).toEqual([])
})
