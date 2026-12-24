import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { openDesign, watchForProblems } from "./helpers"

const house = JSON.parse(readFileSync(new URL("../../../services/api/tests/data/house.json", import.meta.url), "utf8")) as { scene: object }

test("the heat in every room is calculated for a year and shown hour by hour", async ({ page }) => {
  const problems = watchForProblems(page)
  await openDesign(page, house.scene)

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
