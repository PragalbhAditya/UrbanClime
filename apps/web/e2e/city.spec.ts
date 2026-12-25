import { expect, test, type Page } from "@playwright/test"
import { api, newProject, offlineMap, PLOT, projectId, watchForProblems } from "./helpers"

/** Made up for testing: four squares, the west 30 °C and the east 44.6 °C. A real study needs other people's servers. */
const [WEST, SOUTH, EAST, NORTH] = [85.12, 25.6, 85.16, 25.636]
const JOB = "0199a000-0000-7000-8000-0000000000c1"

const cells = [0, 1].flatMap((column) => [0, 1].map((row) => {
  const [lon, lat] = [WEST + 0.01 + column * 0.02, SOUTH + 0.009 + row * 0.018]
  const ring = [[lon - 0.01, lat - 0.009], [lon + 0.01, lat - 0.009], [lon + 0.01, lat + 0.009], [lon - 0.01, lat + 0.009], [lon - 0.01, lat - 0.009]]
  const hot = column === 1
  return {
    type: "Feature", geometry: { type: "Polygon", coordinates: [ring] },
    properties: { id: `${"AB"[column]}${2 - row}`, lon, lat, surface_temperature_c: hot ? 44.6 : 30, relative_temperature_c: hot ? 7.3 : -7.3, looks: 5, ndvi: 0.2, ndbi: 0, trees: hot ? 0 : 60, grass: 0, crops: 0, built: hot ? 100 : 40, bare: 0, water: 0,
      people: 4000, people_per_km2: 1000, hottest: hot, most_people: hot, least_green: hot, priority: hot ? 3 : 0 },
  }
})) // prettier-ignore

const variable = (name: string) => ({ name, meaning: "Made up", unit: "°C", source: "Landsat", resolution: "2 km cells" })
const dataset = {
  asked: { months: [3, 5] },
  view: { bounds: [WEST, SOUTH, EAST, NORTH], width: 40, height: 40, picture: "view_picture.jpg", layers: [{ variable: "surface_temperature_c", file: "view_surface_temperature_c.png", scale: 100 }] },
  variables: ["surface_temperature_c", "priority", "ndvi"].map(variable),
  sources: [{ name: "Landsat", provider: "Made up", licence: "None", credit: "Made up for testing", doi: null, accessed: "today" }],
  method: { name: "Made up", version: "1", formulas: [] }, assumptions: [], limits: [],
} // prettier-ignore

const study = (project_id: string, status: string) => ({
  id: JOB, project_id, name: "Made-up town", engine: "city", status, progress: status === "completed" ? 1 : 0.3, engine_name: "Made up", engine_version: "1", validation: "unvalidated",
  settings: { months: [3, 5], years: [2024, 2026] }, assumptions: [], warnings: [], error: null, retry_of: null, asked_by: "Asha",
  created_at: new Date().toISOString(), started_at: null, finished_at: null, outputs: [{ name: "cells.csv", size_bytes: 10, sha256: "" }],
  summary: status !== "completed" ? {} : { area_km2: 16, cells: 4, cell_m: 2000, years: [2024, 2026], passes: 5, local_time: "10:18", typical_land_c: 37.3, coolest_5_c: -7.3, hottest_5_c: 7.3, uncertainty_k: 2, people: 16000,
    exposure: [{ from_c: 4, to_c: null, people: 8000 }], by_cover: [], tree_m2_per_person: 5, priority_cells: 2, priority_people: 8000, history: null },
}) // prettier-ignore

/** A picture as the engine writes it: red and green hold the number, blue says that there is one. */
const picture = (page: Page) =>
  page.evaluate(() => {
    const canvas = Object.assign(document.createElement("canvas"), { width: 40, height: 40 })
    const image = new ImageData(40, 40)
    for (let i = 0; i < 1600; i++) {
      const number = (i % 40 < 20 ? 3000 : 4460) + 32768
      image.data.set([number >> 8, number & 255, 1, 255], i * 4)
    }
    canvas.getContext("2d")!.putImageData(image, 0, 0)
    return canvas.toDataURL("image/png").split(",")[1]!
  })

test("a city heat study is asked for, and its map tells the value under the pointer", async ({ page }) => {
  const problems = watchForProblems(page)
  await offlineMap(page)
  await newProject(page)
  const project = projectId(page)
  await api(page, "PUT", `/projects/${project}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const png = Buffer.from(await picture(page), "base64")
  let status = ""
  let sent: { box: number[] } | null = null
  await page.route(/\/heat-maps(\/|$)/, async (route) => {
    const address = route.request().url()
    if (address.endsWith("dataset.json")) return route.fulfill({ json: dataset })
    if (address.endsWith("cells.geojson")) return route.fulfill({ json: { type: "FeatureCollection", features: cells } })
    if (address.endsWith(".png")) return route.fulfill({ contentType: "image/png", body: png })
    if (route.request().method() === "POST") {
      sent = route.request().postDataJSON() as { box: number[] }
      status = "running"
      return route.fulfill({ status: 201, json: study(project, status) })
    }
    const items = status ? [study(project, status)] : []
    if (status === "running") status = "completed" // by the next look
    return route.fulfill({ json: { items, total: items.length, working: true } })
  })

  await page.getByRole("link", { name: "Open city heat" }).click()
  await page.getByRole("button", { name: "New study" }).click()
  const map = page.getByTestId("city-map")
  await expect(map).toHaveAttribute("data-ready", "true")
  await page.getByLabel("West to east (km)").fill("12")
  await map.click({ position: { x: 100, y: 100 } }) // moves the area to the north-west
  await page.getByRole("button", { name: "Start the study" }).click()
  await expect(page.getByRole("progressbar")).toBeVisible()
  const [west, south, east, north] = sent!.box as [number, number, number, number]
  expect((east - west) * 111.32 * Math.cos((25.7 * Math.PI) / 180)).toBeCloseTo(12, 0)
  expect((west + east) / 2).toBeLessThan(85.14)
  expect((south + north) / 2).toBeGreaterThan(25.63)

  await expect(map).toHaveAttribute("data-drawn", "picture", { timeout: 10_000 }) // without touching the page
  await expect(map).toHaveAttribute("data-ready", "true")
  await expect(page.getByRole("heading", { name: "Cell B2" })).toBeVisible() // where the plot is
  const { width, height } = (await map.boundingBox())!
  const reading = page.getByRole("figure", { name: "Surface temperature" }).getByRole("status")
  await map.hover({ position: { x: width / 2 - 60, y: height / 2 } })
  await expect(reading).toHaveText("30.0 °C at the surface")
  await map.hover({ position: { x: width / 2 + 60, y: height / 2 } })
  await expect(reading).toHaveText("44.6 °C at the surface")
  await map.hover({ position: { x: 5, y: 5 } })
  await expect(reading).toHaveText("Nothing known here")

  await map.click({ position: { x: width / 2 - 60, y: height / 2 - 60 } })
  await expect(page.getByRole("region", { name: "Cell A1" })).toContainText("7.3 °C cooler than typical land")
  await page.getByRole("button", { name: "Show them on the map" }).click()
  await expect(map).toHaveAttribute("data-drawn", "cells")
  await expect(map).toBeInViewport()
  await expect(page.getByRole("figure", { name: "Where to look first" })).toContainText("All three")
  expect(problems).toEqual([])
})
