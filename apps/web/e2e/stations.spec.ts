import { readFile } from "node:fs/promises"
import { expect, test } from "@playwright/test"
import { api, newProject, offlineMap, PLOT, projectId, watchForProblems } from "./helpers"

test("a station is registered, sends readings, is calibrated and retired", async ({ page, playwright }) => {
  const problems = watchForProblems(page)
  await offlineMap(page)
  await newProject(page)
  await api(page, "PUT", `/projects/${projectId(page)}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  await page.getByRole("link", { name: "Open stations" }).click()
  await page.getByRole("button", { name: "Add station" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Rooftop")
  await expect(page.getByLabel("Position")).toHaveValue("25.61715, 85.14320") // the middle of the plot
  await expect(page.getByTestId("station-map")).toHaveAttribute("data-ready", "true")
  await page.getByTestId("station-map").click({ position: { x: 60, y: 60 } })
  await expect(page.getByLabel("Position")).not.toHaveValue("25.61715, 85.14320")
  await page.getByRole("button", { name: "Register station" }).click()
  const config = JSON.parse(await page.getByLabel("config.json").inputValue()) as { url: string; key: string }
  await page.getByRole("button", { name: "Done" }).click()
  await expect(page.getByText("Rooftop hasn't sent anything yet")).toBeVisible()

  // A station is a separate program: no cookie, no page
  const board = await playwright.request.newContext()
  const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString()
  const send = (at: string, air_temperature: number) =>
    board.post(config.url, { headers: { Authorization: `Bearer ${config.key}` }, data: { readings: [{ at, values: { air_temperature, relative_humidity: 40 } }] } })
  for (const n of [20, 15, 10]) expect((await send(minutesAgo(n), 30 + n / 10)).status()).toBe(200)

  const latest = page.getByLabel("Latest readings")
  await expect(latest).toContainText("31 °C", { timeout: 20_000 }) // without touching the page
  await expect(page.getByRole("img", { name: "Air temperature over time" })).toBeVisible()
  await expect(page.getByText("Online, last heard")).toBeVisible()

  await page.getByRole("button", { name: "Calibrate" }).click()
  await page.getByLabel("Air temperature (°C)").fill("-0.5")
  await page.getByLabel("Compared with").fill("Reference thermometer")
  await page.getByRole("button", { name: "Save correction" }).click()
  await expect(page.getByText(/against Reference thermometer. Correction: air temperature -0.5 °C/)).toBeVisible()
  expect((await send(minutesAgo(5), 32)).status()).toBe(200)
  await expect(latest).toContainText("31.5 °C", { timeout: 20_000 })

  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download CSV" }).click()])
  const rows = (await readFile(await download.path(), "utf8")).trim().split("\n")
  expect(rows[0]).toBe("time_utc,time_local,variable,unit,measured,correction,value,problem")
  expect(rows.filter((r) => r.includes(",air_temperature,")).at(-1)).toMatch(/,air_temperature,°C,32,-0.5,31.5,$/)

  await page.getByRole("button", { name: "Retire" }).click()
  await page.getByRole("button", { name: "Retire station" }).click()
  await expect(page.getByText(/^Retired, last heard/)).toBeVisible()
  expect((await send(minutesAgo(1), 32)).status()).toBe(401)
  await expect(latest).toContainText("31.5 °C") // what it measured stays
  expect(problems).toEqual([])
})
