import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"
import { madeUpYear, newProject, offlineMap, watchForProblems } from "./helpers"

test.setTimeout(170_000) // four real calculations for each of two designs

/** The complete workflow of the product specification (section 23), through the screens a customer uses. */
test("from an empty account to a report", async ({ page }) => {
  const problems = watchForProblems(page)
  await offlineMap(page)

  // 1, 2. Register and create a project
  await newProject(page, "House by the river")
  const project = page.url()
  await page.locator('input[type="file"]').setInputFiles({ name: "made-up.epw", mimeType: "text/plain", buffer: Buffer.from(madeUpYear()) })
  await expect(page.getByRole("link", { name: "made-up.epw" })).toBeVisible()

  // 3. Draw the land
  await page.getByRole("link", { name: "Add the plot" }).click()
  await expect(page.getByTestId("map")).toHaveAttribute("data-ready", "true", { timeout: 15_000 })
  await page.getByLabel("Find a place or coordinates").fill("25.617, 85.143")
  await page.getByRole("button", { name: "Search" }).click()
  await expect(page.locator("output")).toHaveText("25.61700° N, 85.14300° E")
  await page.getByRole("button", { name: "Draw plot" }).click()
  const map = (await page.getByTestId("map").boundingBox())!
  const corners = [[-90, -70], [90, -70], [90, 70], [-90, 70], [-90, -70]] as const
  for (const [x, y] of corners) {
    const at = [map.x + map.width / 2 + x, map.y + map.height / 2 + y] as const
    await page.mouse.move(...at, { steps: 4 })
    await page.mouse.click(...at)
    await page.waitForTimeout(350) // slower than a double click, which would zoom
  }
  await page.getByRole("button", { name: "Save plot" }).click()
  await expect(page.getByText("Version 1, saved")).toBeVisible()

  // 4. Add a building
  await page.goto(project)
  await page.getByRole("button", { name: "New design" }).click()
  await expect(page.locator("canvas")).toBeVisible({ timeout: 15_000 })
  await page.getByText("Add by size").click()
  await page.getByRole("button", { name: "Add building" }).click() // 10 by 8 m, in the middle of the plot
  await page.getByRole("button", { name: "Plan", exact: true }).click()
  await expect(page.getByRole("img", { name: "North arrow" })).toHaveCSS("transform", "matrix(1, 0, 0, 1, 0, 0)")

  // 6, 7. Rooms and windows. The scale comes from the plot, so find the walls by the plot's size on the screen
  const canvas = (await page.locator("canvas").boundingBox())!
  const plot = await page.evaluate(async () => {
    const [, , , , id, , design] = location.pathname.split("/")
    return ((await (await fetch(`/api/v1/projects/${id}/designs/${design}/surroundings`)).json()) as { plot: { coordinates: [number, number][][] } }).plot.coordinates[0]!
  })
  const [xs, ys] = [plot.map((p) => p[0]), plot.map((p) => p[1])]
  const zoom = Math.min(canvas.width, canvas.height) / (Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) * 1.35)
  const click = async (x: number, y: number) => {
    const at = [canvas.x + canvas.width / 2 + x * zoom, canvas.y + canvas.height / 2 - y * zoom] as const
    await page.mouse.move(...at, { steps: 4 })
    await page.mouse.click(...at)
  }
  await page.getByRole("button", { name: "Partition" }).click()
  await click(0, 3)
  await click(0, -3)
  await expect(page.getByRole("region", { name: "Room 2" })).toBeVisible()
  await page.getByLabel("Use", { exact: true }).selectOption("Bedroom")
  await page.getByRole("button", { name: "Window" }).click()
  for (const [x, y] of [[-2.5, -4], [2.5, -4], [5, 0]] as const) {
    await click(x, y)
    await expect(page.getByRole("region", { name: "Window" })).toBeVisible()
  }

  // 5. Create floors
  await page.getByRole("button", { name: "Add a storey on Building 1" }).click()

  // 8, 9. Landscape, then save
  await page.getByRole("button", { name: "Site", exact: true }).click()
  await page.getByRole("button", { name: "Tree", exact: true }).click()
  await click(-3, -8)
  await page.keyboard.press("Escape")
  await page.getByRole("button", { name: "Save design" }).click()
  await expect(page.getByRole("button", { name: "Version 2" })).toBeVisible()

  // 10, 11, 12. Sunlight, daylight and heat
  await page.getByRole("button", { name: "Analyse" }).click()
  const calculate = page.getByRole("button", { name: "Calculate", exact: true })
  await page.getByLabel("Date").fill("2026-06-10")
  await calculate.click()
  await expect(page.getByRole("figure", { name: "Hours of direct sun" }).getByText("from version 2 of")).toBeVisible({ timeout: 30_000 })
  await page.getByLabel("Study").selectOption("Daylight in rooms")
  await page.getByLabel("When", { exact: true }).selectOption("Working hours of a year")
  await page.getByRole("button", { name: "Use it" }).click()
  await calculate.click()
  await expect(page.getByRole("figure").getByText(/Radiance 6/)).toBeVisible({ timeout: 60_000 })
  await page.getByLabel("Study").selectOption("Heat in rooms")
  await calculate.click()
  await expect(page.getByRole("figure", { name: "Operative temperature", exact: true }).getByText(/EnergyPlus 26\.2\.0/)).toBeVisible({ timeout: 40_000 })

  // 13. Make an alternative and compare the two
  await page.goto(project)
  await page.getByRole("link", { name: "Compare designs" }).click()
  await page.getByRole("article", { name: "Insulate the roof" }).getByRole("button", { name: "Make this design" }).click()
  const table = page.getByRole("table", { name: "Designs compared" })
  await page.getByRole("button", { name: "Run heat in rooms for Option A, insulated roof" }).click()
  const cells = table.getByRole("row", { name: /^Hottest it feels in any of them/ }).getByRole("cell")
  await expect(cells.nth(1)).toHaveText(/°C less, the best$/, { timeout: 40_000 })

  // 14. Generate the report
  await page.goto(project)
  await page.getByRole("link", { name: "Open reports" }).click()
  await page.getByRole("link", { name: "New report" }).click()
  await page.getByLabel("Prepared for").fill("Ravi")
  const inside = page.getByRole("table", { name: "Results that go in" })
  await expect(inside.getByRole("row", { name: /^Heat in rooms/ }).getByRole("cell")).toHaveText(["Goes in", "Goes in"])
  await expect(inside.getByRole("row", { name: /^Daylight through a year/ }).getByRole("cell")).toHaveText(["Goes in", "Not calculated"])
  await page.getByRole("button", { name: "Make the report" }).click()
  const report = page.getByRole("article", { name: "House by the river" })
  const link = report.getByRole("link", { name: /^Download PDF/ })
  await expect(link).toBeVisible({ timeout: 30_000 })
  await expect(report).toContainText("Option A (version 2) and Option A, insulated roof (version 1)")
  await report.getByText("What it found").click()
  await expect(report).toContainText("Rooms are too hot for the shortest time in Option A, insulated roof")
  await report.getByText(/^What it couldn't say/).click()
  await expect(report).toContainText("Daylight through a year was not calculated for Option A, insulated roof.")
  for (const [name, file, start] of [[/^Download PDF/, "House by the river.pdf", "%PDF-"], [/^Download data/, "House by the river, data.zip", "PK"]] as const) {
    const saving = page.waitForEvent("download")
    await report.getByRole("link", { name }).click()
    const saved = await saving
    expect(saved.suggestedFilename()).toBe(file)
    expect(readFileSync(await saved.path()).subarray(0, start.length).toString("latin1")).toBe(start)
  }
  await page.getByRole("link", { name: "Dashboard" }).click()
  await expect(page.getByRole("region", { name: "Recent reports" }).getByRole("link", { name: "House by the river" })).toBeVisible()
  expect(problems).toEqual([])
})
