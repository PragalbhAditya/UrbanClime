import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"
import { heatStress, hourIn, scaleFor, spanName, type Result, type SurfaceFile } from "./results"
import { useSun } from "./store"

vi.mock("./viewport", () => ({
  default: ({ result }: { result: Result | null }) => <div data-testid="viewport">{result?.grids.map((g) => <p key={g.id}>{result.read(g.values[result.frame]![0]!)}</p>)}</div>,
}))

const DESIGN = "0199a000-0000-7000-8000-0000000000d1"
const JOB = "0199a000-0000-7000-8000-0000000000e2"
const WEATHER = "0199a000-0000-7000-8000-0000000000f1"
const JOBS = `/projects/${PROJECT}/simulations`
const BASE = `/projects/${PROJECT}/designs/${DESIGN}`
const design = {
  id: DESIGN, project_id: PROJECT, name: "Option A", revision: 1, note: "", saved_by: "Asha", saved_at: "2026-12-24T10:00:00Z",
  created_at: "2026-12-24T10:00:00Z", archived_at: null, scene: house.scene,
} // prettier-ignore
const weather = {
  id: WEATHER, name: "NASA POWER, 2025", origin: "modelled", source: "NASA Langley Research Center, POWER project", licence: "", latitude: 25.6, longitude: 85.1,
  elevation_m: 50, utc_offset_h: 5, distance_km: 4, notes: ["Modelled, not measured at the site."], summary: { mean_c: 26, min_c: 6.2, max_c: 45.5 }, created_at: "2026-12-24T10:00:00Z",
} // prettier-ignore

const STARTS = Array.from({ length: 24 }, (_, h) => `2025-05-20T${String(h).padStart(2, "0")}:30`)
const hours = STARTS.map((starts_at, h) => ({
  starts_at, air_c: 28 + h / 2, humidity_percent: 40, wind_m_s: 2.5, global_w_m2: 0, shaded_percent: h > 5 && h < 18 ? 20 + h : null,
  utci_mean_c: 26 + h, utci_lowest_c: 25 + h, utci_highest_c: 28 + h, mean_radiant_temperature_mean_c: 30 + h,
})) // prettier-ignore
const job = (more: Partial<Schemas["SimulationOut"]> = {}): Schemas["SimulationOut"] => ({
  id: JOB, project_id: PROJECT, design_id: DESIGN, design_name: "Option A", design_revision: 1, engine: "outdoor", status: "completed", progress: 1,
  settings: { date: null, cell_m: 1, other_ground: "soil" }, engine_name: "SOLWEIG", engine_version: "0.1.0b106", validation: "benchmarked", assumptions: ["Shadows are for the middle of each hour."], warnings: [],
  summary: {
    date: "2025-05-20", hours, hottest: hours[14], strong_heat_stress_mean_h: 11.5, weather: "NASA POWER, 2025", cell_m: 1, points: 1, cover: { built: 30, paved: 0, grass: 12, soil: 58, water: 0, under_crowns_or_canopies: 6 },
    maps: [{ file: "utci.json", variable: "utci" }, { file: "strong_heat_stress.json", variable: "strong_heat_stress" }],
  } as unknown as Schemas["SimulationOut"]["summary"],
  error: null, retry_of: null, asked_by: "Asha", created_at: "2026-12-24T10:00:00Z", started_at: null, finished_at: null,
  outputs: ["hourly.csv", "places.csv", "site.INX"].map((name) => ({ name, size_bytes: 1, sha256: "b" })), ...more,
}) // prettier-ignore
const grid = { id: "ground", kind: "ground", object_id: null, name: "Ground", origin: [0, 0, 0], u: [1, 0, 0], v: [0, 1, 0], cell_u: 1, cell_v: 1, nu: 1, nv: 1 }
const utci: SurfaceFile = { variable: "utci", unit: "°C", period: "hour", frames: STARTS, surfaces: [{ ...grid, values: STARTS.map((_, h) => [26 + h]) }] }
const stress: SurfaceFile = { variable: "strong_heat_stress", unit: "h", period: "day", frames: ["2025-05-20"], surfaces: [{ ...grid, values: [[12]] }] }

beforeEach(() => useSun.setState(useSun.getInitialState(), true))

async function open(jobs: Schemas["SimulationOut"][] = []) {
  const app = start(`/o/${ORG}/projects/${PROJECT}/designs/${DESIGN}`, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: { body: project(["view", "edit", "simulate"] as never) },
    [`GET ${BASE}`]: { body: design },
    [`GET ${BASE}/surroundings`]: { body: { plot: null, features: [], time_zone: "Asia/Kolkata" } },
    [`GET /organizations/${ORG}/library`]: { body: { materials: [], constructions: [], defaults: { wall: "w", floor: "f", roof: "r", window: "g", door: "d" }, surfaces: {}, hours: {} } },
    [`GET ${JOBS}`]: { body: { items: jobs, total: jobs.length, engines: { solar: true, daylight: true, energy: true, outdoor: true } } },
    [`GET ${JOBS}/${JOB}/outputs/utci.json`]: { body: utci },
    [`GET ${JOBS}/${JOB}/outputs/strong_heat_stress.json`]: { body: stress },
    [`GET /projects/${PROJECT}/weather`]: { body: { items: [weather], total: 1 } },
    [`GET /projects/${PROJECT}/files`]: { body: { items: [], total: 0 } },
    [`POST ${JOBS}`]: { status: 201, body: job() },
  })
  await app.user.click(await screen.findByRole("button", { name: "Analyse" }))
  const panel = within(await screen.findByRole("region", { name: "Analysis" }))
  return { ...app, panel, sent: () => app.calls.filter((c) => c.key === `POST ${JOBS}`).map((c) => (c.body as { settings: object }).settings) }
}

test("a day outdoors is calculated with the weather, day and ground chosen", async () => {
  const { user, panel, sent } = await open()
  await user.selectOptions(panel.getByLabelText("Study"), "Heat outdoors")
  expect(panel.getByRole("button", { name: "Calculate" })).toBeDisabled() // it needs weather
  await user.selectOptions(await panel.findByLabelText("Weather"), "NASA POWER, 2025")
  await user.click(panel.getByRole("button", { name: "Calculate" }))
  await waitFor(() => expect(sent()).toHaveLength(1))
  expect(sent()[0]).toEqual({ engine: "outdoor", weather_id: WEATHER, date: null, cell_m: 1, ground_margin_m: 0, other_ground: "soil", include_surroundings: true })
  fireEvent.change(panel.getByLabelText("Date"), { target: { value: "2026-06-21" } })
  await user.selectOptions(panel.getByLabelText("Day"), "The date above")
  await user.selectOptions(panel.getByLabelText("Detail"), "0.5 m cells")
  await user.selectOptions(panel.getByLabelText("Ground"), "10 m beyond it")
  await user.selectOptions(panel.getByLabelText("Where no surface is drawn"), "Grass")
  await user.click(panel.getByLabelText(/Include nearby/))
  await user.click(panel.getByRole("button", { name: "Calculate" }))
  await waitFor(() => expect(sent()).toHaveLength(2))
  expect(sent()[1]).toMatchObject({ date: "2026-06-21", cell_m: 0.5, ground_margin_m: 10, other_ground: "grass", include_surroundings: false })
})

test("the map follows the time slider, on the day of the result", async () => {
  const { user, panel } = await open([job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  const view = within(screen.getByTestId("viewport"))
  await waitFor(() => expect(useSun.getState().day.slice(4)).toBe("-05-20")) // so shadows on screen fit the map
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: String(14 * 60 + 45) } })
  expect(await view.findByText("Feels like 40.0 °C (UTCI), very strong heat stress")).toBeVisible()
  const legend = within(screen.getByRole("figure", { name: "How hot it feels" }))
  expect(legend.getByText("20 May 2025, 14:30 to 15:30, NASA POWER, 2025, 1 m cells")).toBeVisible()
  expect(legend.getByText(/It is not the air temperature/)).toBeInTheDocument()
  // The whole day is on one scale, unless asked otherwise.
  expect(legend.getByText("26")).toBeVisible()
  await user.click(panel.getByLabelText("Fit the colours to this hour"))
  expect(legend.queryByText("26")).not.toBeInTheDocument()
  expect(legend.getByText("40")).toBeVisible()
  // The hours of this day begin at half past, so 00:10 is in its last hour.
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: "10" } })
  expect(await view.findByText("Feels like 49.0 °C (UTCI), extreme heat stress")).toBeVisible()
})

test("the numbers beside the map are for the same hour, and say when the sun is down", async () => {
  const { user, panel } = await open([job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  await panel.findByText("Average on open ground, 20 May 2025, 11:30 to 12:30")
  await user.click(panel.getByRole("button", { name: "Go to the hottest hour" }))
  expect(panel.getByText("Average on open ground, 20 May 2025, 14:30 to 15:30")).toBeVisible()
  expect(panel.getByRole("row", { name: "Feels like (UTCI) 40.0 °C" })).toBeVisible()
  expect(panel.getByRole("row", { name: "From the coolest to the hottest spot 39.0 to 42.0 °C" })).toBeVisible()
  expect(panel.getByRole("row", { name: "Ground in shade 34%" })).toBeVisible()
  expect(panel.getByRole("row", { name: "Bare soil 58%" })).toBeVisible()
  expect(panel.queryByRole("row", { name: /^Water/ })).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: "60" } })
  expect(panel.getByRole("row", { name: "Ground in shade The sun is down" })).toBeVisible()
  expect(panel.getByRole("link", { name: "Download the site for ENVI-met" })).toHaveAttribute("href", expect.stringMatching(/site\.INX$/))
})

test("playing the day goes on after sunset", async () => {
  const { user, panel } = await open([job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  await panel.findByText(/^Average on open ground/)
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: "1200" } })
  await user.click(screen.getByRole("button", { name: "Play the day" }))
  await waitFor(() => expect(useSun.getState().minute).toBeGreaterThan(1200))
  await user.click(screen.getByRole("button", { name: "Pause" }))
})

test("playing never steps back, though a frame begins before the click is handled", async () => {
  const { user, panel } = await open([job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  await panel.findByText(/^Average on open ground/)
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: "1200" } })
  let now = performance.now() - 500
  vi.stubGlobal("requestAnimationFrame", (step: (at: number) => void) => setTimeout(() => step((now += 16)), 1))
  vi.stubGlobal("cancelAnimationFrame", clearTimeout)
  const seen: number[] = []
  const stop = useSun.subscribe(({ minute }) => seen.push(minute))
  await user.click(screen.getByRole("button", { name: "Play the day" }))
  await waitFor(() => expect(seen.length).toBeGreaterThan(5))
  await user.click(screen.getByRole("button", { name: "Pause" }))
  stop()
  expect(Math.min(...seen)).toBeGreaterThanOrEqual(1200)
})

test("the map of hours covers the whole day", async () => {
  const { user, panel } = await open([job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  await user.selectOptions(await panel.findByLabelText("Map"), "Hours of strong heat stress")
  const legend = within(await screen.findByRole("figure", { name: "Hours of strong heat stress" }))
  expect(legend.getByText("20 May 2025, day and night, NASA POWER, 2025, 1 m cells")).toBeVisible()
  expect(panel.queryByLabelText("Fit the colours to this hour")).not.toBeInTheDocument()
  expect(screen.getByText("12 hours of strong heat stress or worse")).toBeInTheDocument()
})

test("where UTCI isn't defined it says so instead of showing a number", async () => {
  const blank = hours.map((h) => ({ ...h, utci_mean_c: null, utci_lowest_c: null, utci_highest_c: null }))
  const { user, panel } = await open([job({ summary: { ...job().summary, hours: blank, hottest: blank[0] } as never })])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  expect(await panel.findByRole("row", { name: "Feels like (UTCI) Not defined" })).toBeVisible()
  expect(panel.queryByText(/heat stress on average\./)).not.toBeInTheDocument()
})

test("hours, names and scales", () => {
  expect(spanName("2025-06-10T23:30")).toBe("10 Jun 2025, 23:30 to 00:30")
  expect([0, 29, 30, 1439].map((m) => hourIn(STARTS, m))).toEqual([23, 23, 0, 23])
  expect(hourIn(STARTS.map((s) => s.replace(":30", ":00")), 0)).toBe(0)
  expect([8, 25.9, 26, 32, 38, 46].map(heatStress)).toEqual(["Cold stress", "No heat stress", "Moderate heat stress", "Strong heat stress", "Very strong heat stress", "Extreme heat stress"])
  const values = [[41, null, 58.5]]
  expect(scaleFor("mean_radiant_temperature", [{ ...grid, values }]).stops).toEqual([40, 45, 50, 55, 60])
  expect(scaleFor("utci", [{ ...grid, values: [[30.9], [52.1]] }]).stops).toEqual([30, 36, 42, 48, 54])
  expect(scaleFor("shade", [{ ...grid, values: [[3, 40]] }]).stops).toEqual([0, 25, 50, 75, 100])
  expect(scaleFor("direct_sun_hours", [{ ...grid, values: [[9.2, 3]] }]).stops).toEqual([0, 5, 10])
  expect(scaleFor("shade", [{ ...grid, values: [[null]] }]).over).toBe(false)
})
