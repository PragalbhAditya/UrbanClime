import { expect, test, type Page } from "@playwright/test"
import { newProject, offlineMap, watchForProblems } from "./helpers"

async function openNewMap(page: Page) {
  await newProject(page)
  await page.getByRole("link", { name: "Add the plot" }).click()
  await mapIsReady(page)
}

const mapIsReady = (page: Page) => expect(page.getByTestId("map")).toHaveAttribute("data-ready", "true", { timeout: 15_000 })

async function areaShown(page: Page) {
  const text = await page.locator("dt", { hasText: /^Area$/ }).locator("xpath=following-sibling::dd").innerText()
  return Number(text.replace(/[^\d.]/g, ""))
}

const savedPlot = (page: Page) =>
  page.evaluate(async () => {
    const id = location.pathname.split("/")[4]
    return (await (await fetch(`/api/v1/projects/${id}/site`)).json()) as { revision: number; boundary: { coordinates: number[][][] } }
  })

test("a plot can be drawn, adjusted, saved and reopened", async ({ page }) => {
  const problems = watchForProblems(page)
  await offlineMap(page)
  await openNewMap(page)

  await page.getByLabel("Find a place or coordinates").fill("25.617, 85.143")
  await page.getByRole("button", { name: "Search" }).click()
  await expect(page.locator("output")).toHaveText("25.61700° N, 85.14300° E")

  await page.getByRole("button", { name: "Draw plot" }).click()
  const box = (await page.getByTestId("map").boundingBox())!
  const at = (x: number, y: number) => [box.x + box.width / 2 + x, box.y + box.height / 2 + y] as const
  const corners = [at(-120, -80), at(120, -80), at(120, 80), at(-120, 80)]
  for (const [x, y] of [...corners, corners[0]!]) {
    await page.mouse.move(x, y, { steps: 4 })
    await page.mouse.click(x, y)
    await page.waitForTimeout(350) // slower than a double click, which would zoom
  }
  await expect(page.getByText("4 sides")).toBeVisible()
  const drawn = await areaShown(page)

  await page.mouse.move(...corners[2]!)
  await page.mouse.down()
  await page.mouse.move(...at(200, 140), { steps: 12 })
  await page.mouse.up()
  await expect.poll(() => areaShown(page)).toBeGreaterThan(drawn * 1.2)
  const adjusted = await areaShown(page)

  await page.getByRole("button", { name: "Save plot" }).click()
  await expect(page.getByText("Version 1, saved")).toBeVisible()
  const saved = await savedPlot(page)

  await page.reload()
  await mapIsReady(page)
  expect(await areaShown(page)).toBe(adjusted)
  expect(await savedPlot(page)).toEqual(saved)

  // Opening it for editing and saving without a change must not move anything.
  await page.getByRole("button", { name: "Edit corners" }).click()
  await page.getByRole("button", { name: "Save plot" }).click()
  await expect(page.getByText("Version 2, saved")).toBeVisible()
  expect((await savedPlot(page)).boundary).toEqual(saved.boundary)
  expect(problems).toEqual([])
})

test("dimensions and things placed by hand", async ({ page }) => {
  await offlineMap(page)
  await openNewMap(page)
  await page.getByLabel("Find a place or coordinates").fill("25.617, 85.143")
  await page.getByRole("button", { name: "Search" }).click()
  await expect(page.locator("output")).toHaveText("25.61700° N, 85.14300° E")
  await page.getByRole("button", { name: "Enter dimensions" }).click()
  await page.getByLabel("Width (m)").fill("40")
  await page.getByLabel("Depth (m)").fill("25")
  await page.getByRole("button", { name: "Place plot" }).click()
  await expect(page.getByText("1,000 m²")).toBeVisible()
  await page.getByRole("button", { name: "Save plot" }).click()
  await expect(page.getByText("Version 1, saved")).toBeVisible()

  await page.getByLabel("Add something by hand").selectOption({ label: "Tree" })
  await page.getByRole("button", { name: "Place on map" }).click()
  const box = (await page.getByTestId("map").boundingBox())!
  await page.mouse.click(box.x + box.width / 2 + 40, box.y + box.height / 2)
  await page.getByLabel("Height (m)").fill("7.5")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByRole("checkbox", { name: /Trees/ })).toBeVisible()

  await page.reload()
  await mapIsReady(page)
  await page.waitForTimeout(500)
  await page.mouse.click(box.x + box.width / 2 + 40, box.y + box.height / 2)
  await expect(page.getByRole("region", { name: "Tree" })).toBeVisible()
  await expect(page.getByLabel("Height (m)")).toHaveValue("7.5")
})
