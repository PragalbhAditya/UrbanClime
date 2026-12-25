import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { api, openDesign, projectId, watchForProblems } from "./helpers"

const house = JSON.parse(readFileSync(new URL("../../../services/api/tests/data/house.json", import.meta.url), "utf8")) as { scene: object }

test("a suggestion becomes a second design, and both are simulated and compared", async ({ page }) => {
  const problems = watchForProblems(page)
  await openDesign(page, house.scene)
  const project = projectId(page)
  const design = page.url().split("/designs/")[1]!
  const { items: [epw] } = await api<{ items: { id: string }[] }>(page, "GET", `/projects/${project}/files`)
  const weather = await api<{ id: string }>(page, "POST", `/projects/${project}/weather`, { source: "file", file_id: epw!.id })
  await api(page, "POST", `/projects/${project}/simulations`, { design_id: design, settings: { engine: "energy", weather_id: weather.id } })

  await page.goto(page.url().split("/designs/")[0]!)
  await page.getByRole("link", { name: "Compare designs" }).click()
  await expect(page.getByText("There is one design so far.")).toBeVisible()
  const roof = page.getByRole("article", { name: "Insulate the roof" })
  await expect(roof).toContainText("lets through 3.23 W/(m²K)")
  await roof.getByRole("button", { name: "Make this design" }).click()

  const table = page.getByRole("table", { name: "Designs compared" })
  await expect(table.getByRole("columnheader", { name: /Option A, insulated roof/ })).toBeVisible()
  await expect(table.getByRole("img", { name: "Plan of Option A, insulated roof" })).toBeVisible()
  await page.getByRole("button", { name: "Run heat in rooms for Option A, insulated roof" }).click()
  await expect(table.getByText("Run under the same conditions for every design.")).toBeVisible({ timeout: 35_000 })
  const cells = table.getByRole("row", { name: /^Hottest it feels in any of them/ }).getByRole("cell")
  await expect(cells.nth(0)).toHaveText(/^\d\d(\.\d)? °C$/)
  await expect(cells.nth(1)).toHaveText(/^\d\d(\.\d)? °C\d(\.\d+)? °C less, the best$/)

  const choice = page.getByRole("region", { name: "Which to choose" })
  await expect(choice.getByRole("listitem").filter({ hasText: /^Option A, insulated roof/ })).toContainText("None of the others beats it.")

  await page.getByRole("button", { name: "Prices and limits" }).click()
  const form = page.getByRole("dialog")
  await form.getByLabel("Smallest room, at least (m²)").fill("40")
  for (const box of await form.getByLabel(/, to build$/).all()) await box.fill("1000")
  await form.getByRole("button", { name: "Save" }).click()
  await expect(table.getByRole("row", { name: /^Construction cost/ }).getByRole("cell").first()).toHaveText(/^\d+,\d{3} INR$/)
  await expect(table.getByRole("row", { name: /^Your limits/ })).toContainText(/Smallest room at least 40: it is \d+(\.\d+)? in/)

  await page.reload() // what is shown is kept in the address, and prices on the server
  await expect(table.getByRole("columnheader", { name: /Option A, insulated roof/ })).toBeVisible()
  await page.getByRole("article", { name: "Shade the windows" }).or(page.getByRole("article").first()).first().getByRole("link", { name: "Show where" }).click()
  await expect(page).toHaveURL(/\/designs\/.+\?select=/)
  expect(problems).toEqual([])
})
