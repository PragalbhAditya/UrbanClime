import { expect, test, type APIRequestContext, type Page } from "@playwright/test"
import { api, newProject, offlineMap, PLOT, projectId, watchForProblems } from "./helpers"

const HOUR = 3_600_000
const INDIA = 5.5 * HOUR
const DAY = 24 * HOUR
/** The start of a day so many days ago, on the clock in Patna, where these stations stand. */
const midnight = (daysAgo: number) => Math.floor((Date.now() + INDIA) / DAY) * DAY - INDIA - daysAgo * DAY
const date = (daysAgo: number) => new Date(midnight(daysAgo) + INDIA).toISOString().slice(0, 10)

async function station(page: Page, name: string, latitude: number) {
  const body = { name, placement: "outdoors", latitude, longitude: 85.1432, height_m: 2, hardware: "", shielded: true, interval_s: 3600 }
  return api<{ id: string; key: string }>(page, "POST", `/projects/${projectId(page)}/devices`, body)
}

/** Made-up hours for testing: the same weather at both places, and small differences between them each day. */
async function send(board: APIRequestContext, key: string, cooler: number, unlike: number) {
  const readings = []
  for (let at = midnight(63); at < midnight(0); at += HOUR) {
    const day = Math.floor((at - midnight(63)) / DAY)
    const weather = 28 + 3 * Math.sin(day / 6) + 5 * Math.sin(((at - midnight(63)) / DAY) * 2 * Math.PI)
    readings.push({ at: new Date(at + 60_000).toISOString(), values: { air_temperature: weather + 0.3 * Math.sin(day * unlike) - (at >= midnight(30) ? cooler : 0) } })
  }
  for (let n = 0; n < readings.length; n += 500) {
    const sent = await board.post("/api/v1/readings", { headers: { Authorization: `Bearer ${key}` }, data: { readings: readings.slice(n, n + 500) } })
    expect(sent.status()).toBe(200)
    expect(((await sent.json()) as { refused: unknown[] }).refused).toEqual([])
  }
}

test("trees are recorded and checked against a place where nothing changed", async ({ page, playwright, baseURL }) => {
  const problems = watchForProblems(page)
  await offlineMap(page)
  await newProject(page)
  await api(page, "PUT", `/projects/${projectId(page)}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const board = await playwright.request.newContext({ baseURL })
  const [yard, street] = [await station(page, "Yard", 25.6171), await station(page, "Street", 25.618)]
  await Promise.all([send(board, yard.key, 1.6, 2.1), send(board, street.key, 0, 1.3)])

  await page.getByRole("link", { name: "Open interventions" }).click()
  await page.getByRole("button", { name: "Add intervention" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Neem trees")
  await expect(page.getByLabel("Position")).toHaveValue("25.61715, 85.14320") // the middle of the plot
  await page.getByLabel("Measuring began").fill(date(63))
  await page.getByLabel("Works began").fill(date(33))
  await page.getByLabel("Works ended").fill(date(31))
  await page.getByRole("combobox", { name: "Yard", exact: true }).selectOption("At the intervention")
  await page.getByText("Prediction and money").click()
  await page.getByLabel("Predicted change (°C)").fill("-3")
  await page.getByLabel("Where the prediction is from").fill("The nursery")
  await page.getByLabel("Cost", { exact: true }).fill("48000")
  await page.getByRole("button", { name: "Save intervention" }).click()

  // The weather is the same after as before, so a careless comparison would look convincing. It still isn't one.
  await expect(page.getByRole("heading", { name: "No control to compare with" })).toBeVisible()
  await page.getByRole("button", { name: "Edit" }).click()
  await page.getByRole("combobox", { name: "Street", exact: true }).selectOption("Control, nothing changed there")
  await page.getByRole("button", { name: "Save changes" }).click()

  await expect(page.getByRole("heading", { name: "Measured: 1.6 °C cooler" })).toBeVisible()
  await expect(page.getByRole("region", { name: "Predicted beforehand" })).toContainText("3 °C cooler")
  await expect(page.getByRole("region", { name: "Money" })).toContainText("INR 30,")
  await expect(page.getByText(/30 from .* and 30 from /)).toBeVisible()
  const chart = page.getByRole("img", { name: "Daily average of air temperature, day by day" })
  await expect(chart).toBeVisible()
  await chart.focus()
  await page.keyboard.press("ArrowLeft")
  await expect(page.locator("figure")).toContainText(new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(midnight(1)))

  await page.reload()
  await expect(page.getByRole("heading", { name: "Measured: 1.6 °C cooler" })).toBeVisible()
  await page.getByRole("button", { name: "Delete" }).click()
  await page.getByRole("button", { name: "Delete intervention" }).click()
  await expect(page.getByText("No interventions yet")).toBeVisible()
  await page.goto(page.url().replace(/interventions.*/, "stations"))
  await expect(page.getByRole("button", { name: /Yard/ }).first()).toBeVisible() // the stations stay
  expect(problems).toEqual([])
})
