import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { openDesign, watchForProblems } from "./helpers"

const house = JSON.parse(readFileSync(new URL("../../../services/api/tests/data/house.json", import.meta.url), "utf8")) as { scene: { buildings: object[] } }

test("how hot it feels outdoors is calculated for a day and shown hour by hour", async ({ page }) => {
  const problems = watchForProblems(page)
  const tree = { id: "tree-e2e-1", name: "Neem", shape: "tree", kind: "tree", position: [-12, 5], height_m: 8, crown_m: 7, crown_base_m: 2.5, light_through: 0.1 }
  await openDesign(page, { ...house.scene, buildings: [{ ...house.scene.buildings[0], position: [0, -5] }], objects: [tree] })

  await page.getByRole("button", { name: "Analyse" }).click()
  await page.getByLabel("Study").selectOption("Heat outdoors")
  await page.getByRole("button", { name: "Use it" }).click()
  await page.getByLabel("Date").fill("2026-06-10")
  await page.getByLabel("Day", { exact: true }).selectOption("The date above")
  await page.getByRole("button", { name: "Calculate", exact: true }).click()

  const legend = page.getByRole("figure", { name: "How hot it feels", exact: true })
  await expect(legend.getByText(/SOLWEIG 0\.1\.0b106/)).toBeVisible({ timeout: 50_000 })
  await expect(legend.getByText(/^10 Jun 2025, 11:30 to 12:30, made-up\.epw, 1 m cells/)).toBeVisible()
  const cell = (name: RegExp) => page.getByRole("row", { name }).getByRole("cell").first()
  const feels = async () => parseFloat(await cell(/^Feels like/).innerText())
  const noon = await feels()
  expect(noon).toBeGreaterThan(25)
  expect(noon).toBeLessThan(60)
  const shade = parseFloat(await cell(/^Ground in shade/).innerText())
  expect(shade).toBeGreaterThan(1)
  expect(shade).toBeLessThan(40)

  await page.getByLabel("Time of day").fill("120")
  await expect(legend.getByText(/^10 Jun 2025, 01:30 to 02:30/)).toBeVisible()
  await expect(cell(/^Ground in shade/)).toHaveText("The sun is down")
  expect(await feels()).toBeLessThan(noon)

  for (const [link, first] of [["Download as CSV", /utci/i], ["Download the site for ENVI-met", /<ENVI-MET_Datafile>/]] as const) {
    if (link !== "Download as CSV") await page.getByText("Wind and cooling by plants").click()
    const saving = page.waitForEvent("download")
    await page.getByRole("link", { name: link }).click()
    expect(readFileSync(await (await saving).path(), "utf8").split("\n")[0]).toMatch(first)
  }
  expect(problems).toEqual([])
})
