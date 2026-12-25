import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"
import { evenStops, hourOf, roomScale, type RoomFile } from "./results"
import { useStudio, useSun } from "./store"

vi.mock("./viewport", () => ({
  default: ({ result }: { result: { rooms: { name: string; value: number }[]; read: (v: number) => string } | null }) => (
    <div data-testid="viewport">{result?.rooms.map((r) => <p key={r.name}>{`${r.name}: ${result.read(r.value)}`}</p>)}</div>
  ),
}))

const DESIGN = "0199a000-0000-7000-8000-0000000000d1"
const JOB = "0199a000-0000-7000-8000-0000000000e1"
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
const usual = (from: number, to: number, every_day = true) => ({ people: [from, to], lights: [from, to], every_day })
const HOURS = { living: usual(17, 22), bedroom: usual(21, 7), office: usual(9, 18, false) }

const room = (id: string, name: string, more: object) => ({
  room_id: id, name, storey: "Ground floor", building: "House", area_m2: 17.7, volume_m3: 50, mean_c: 27.1, hottest_c: 38.4, hottest_at: "2025-06-04T16:30+05:30", coldest_c: 14.2,
  hot_hours: 2100, hours_in_use: 1825, hot_hours_in_use: 640, cooling_kwh: 0, heating_kwh: 0, hvac_electricity_kwh: 0, lighting_kwh: 50, equipment_kwh: 100, solar_kwh: 900, peak_cooling_w: 0, peak_heating_w: 0, ...more,
}) // prettier-ignore
const months = Array.from({ length: 12 }, (_, i) => ({ month: i + 1, outdoor_mean_c: 20 + i, cooling_kwh: i === 5 ? 300 : 0, heating_kwh: 0, hvac_electricity_kwh: i === 5 ? 100 : 0, lighting_kwh: 5, equipment_kwh: 10, solar_kwh: 80 }))
const job = (more: Partial<Schemas["SimulationOut"]> = {}): Schemas["SimulationOut"] => ({
  id: JOB, project_id: PROJECT, design_id: DESIGN, design_name: "Option A", design_revision: 1, engine: "energy", status: "completed", progress: 1,
  settings: { too_hot_c: 30, windows_ach: 5 }, engine_name: "EnergyPlus", engine_version: "26.2.0", validation: "benchmarked", assumptions: ["Each room is one zone."], warnings: [],
  summary: {
    rooms: [room("living-1", "Living room", {}), room("bedroom-1", "Bedroom", { hottest_c: 33.1, hot_hours_in_use: 12, cooling_kwh: 300 })], months, weather: "NASA POWER, 2025",
    electricity_kwh: 280, electricity_kwh_m2: 10.1, outdoor_max_c: 44.2,
    maps: [{ file: "operative_temperature.json", variable: "operative_temperature" }, { file: "cooling_load.json", variable: "cooling_load" }],
  } as unknown as Schemas["SimulationOut"]["summary"],
  error: null, retry_of: null, asked_by: "Asha", created_at: "2026-12-24T10:00:00Z", started_at: null, finished_at: null,
  outputs: [{ name: "hourly.csv", size_bytes: 1, sha256: "b" }, { name: "sunlight.csv", size_bytes: 1, sha256: "c" }], ...more,
}) // prettier-ignore

// Each room's value is its hour of the day, so that it is plain which hour is shown.
const hourly = (variable: string, unit: string, plus = 0): RoomFile => ({
  variable, unit, period: "hour", start: "2025-01-01T00:30:00+05:30", outdoors: Array.from({ length: 8760 }, (_, h) => 10 + (h % 24)),
  rooms: [["living-1", 20], ["bedroom-1", 15], ["deleted-1", 60]].map(([id, base]) => ({
    id: id as string, name: { "living-1": "Living room", "bedroom-1": "Bedroom" }[id as string] ?? "Since deleted", storey: "Ground floor", building: "House",
    values: Array.from({ length: 8760 }, (_, h) => (base as number) + (h % 24) / 2 + plus),
  })),
}) // prettier-ignore

beforeEach(() => useSun.setState(useSun.getInitialState(), true))

async function open(replies: Parameters<typeof start>[1] = {}, jobs: Schemas["SimulationOut"][] = [], can = ["view", "edit", "simulate"]) {
  const app = start(`/o/${ORG}/projects/${PROJECT}/designs/${DESIGN}`, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: { body: project(can as never) },
    [`GET ${BASE}`]: { body: design },
    [`GET ${BASE}/surroundings`]: { body: { plot: null, features: [], time_zone: "Asia/Kolkata" } },
    [`GET /organizations/${ORG}/library`]: { body: { materials: [], constructions: [], defaults: { wall: "w", floor: "f", roof: "r", window: "g", door: "d" }, surfaces: {}, hours: HOURS } },
    [`GET ${JOBS}`]: { body: { items: jobs, total: jobs.length, engines: { solar: true, daylight: true, energy: true } } },
    [`GET ${JOBS}/${JOB}/outputs/operative_temperature.json`]: { body: hourly("operative_temperature", "°C") },
    [`GET ${JOBS}/${JOB}/outputs/cooling_load.json`]: { body: hourly("cooling_load", "W", 500) },
    [`GET /projects/${PROJECT}/weather`]: { body: { items: [weather], total: 1 } },
    [`GET /projects/${PROJECT}/files`]: { body: { items: [], total: 0 } },
    [`POST ${JOBS}`]: { status: 201, body: job() },
    ...replies,
  })
  await app.user.click(await screen.findByRole("button", { name: "Analyse" }))
  const panel = within(await screen.findByRole("region", { name: "Analysis" }))
  return { ...app, panel, sent: () => app.calls.find((c) => c.key === `POST ${JOBS}`)?.body as { settings: Record<string, unknown> } }
}

test("a year of heat is calculated with the weather, hours and limits chosen", async () => {
  const { user, panel, sent } = await open()
  await user.selectOptions(panel.getByLabelText("Study"), "Heat in rooms")
  expect(panel.getByRole("button", { name: "Calculate" })).toBeDisabled() // it needs weather
  await user.selectOptions(await panel.findByLabelText("Weather"), "NASA POWER, 2025")
  await user.selectOptions(panel.getByLabelText("Windows"), "Stay closed")
  await user.clear(panel.getByLabelText("Too hot above (°C)"))
  await user.type(panel.getByLabelText("Too hot above (°C)"), "32{Tab}")
  await user.click(panel.getByText("When rooms are in use"))
  expect(panel.queryByRole("group", { name: "Office" })).not.toBeInTheDocument() // this design has none
  const bedroom = within(panel.getByRole("group", { name: "Bedroom" }))
  await user.clear(bedroom.getByLabelText("People from"))
  await user.type(bedroom.getByLabelText("People from"), "22{Tab}")
  await user.click(panel.getByRole("button", { name: "Calculate" }))
  await waitFor(() => expect(sent()).toBeDefined())
  expect(sent().settings).toMatchObject({
    engine: "energy", weather_id: WEATHER, windows_ach: null, too_hot_c: 32, closed: "weekend", hvac_hours: "in_use",
    hours: { bedroom: { people: [22, 7], lights: [21, 7], every_day: true }, living: HOURS.living },
  }) // prettier-ignore
  expect(sent().settings.hours).not.toHaveProperty("office")
})

test("weather that was chosen for one study is kept for the next", async () => {
  const { user, panel } = await open()
  const study = (name: string) => user.selectOptions(panel.getByLabelText("Study"), name)
  await study("Daylight in rooms")
  await user.selectOptions(panel.getByLabelText("When"), "Working hours of a year")
  await user.selectOptions(await panel.findByLabelText("Weather"), "NASA POWER, 2025")
  for (const next of ["Heat in rooms", "Heat outdoors"]) {
    await study(next)
    expect(await panel.findByLabelText("Weather")).toHaveValue(WEATHER)
    expect(panel.getByRole("button", { name: "Calculate" })).toBeEnabled()
  }
})

test("rooms show their value for the hour chosen, one value for each room", async () => {
  const { user, panel } = await open({}, [job()])
  fireEvent.change(panel.getByLabelText("Date"), { target: { value: "2026-06-21" } })
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: String(14 * 60 + 45) } })
  // Rows begin at half past in India, so 14:45 is in the hour from 14:30, which is number 14 of the day.
  const view = within(screen.getByTestId("viewport"))
  expect(await view.findByText("Living room: 27.0 °C")).toBeVisible()
  expect(view.getByText("Bedroom: 22.0 °C")).toBeVisible()
  expect(view.queryByText(/Since deleted/)).not.toBeInTheDocument() // only rooms of the storey that is open
  const legend = within(screen.getByRole("figure", { name: "Operative temperature" }))
  for (const text of [/21 Jun, 14:30 to 15:30, NASA POWER, 2025/, /one value for each room/i, /EnergyPlus 26\.2\.0/, /average of the air and the surfaces around you/i]) {
    expect(legend.getByText(text)).toBeVisible()
  }
  fireEvent.change(screen.getByLabelText("Time of day"), { target: { value: "0" } })
  expect(await view.findByText("Living room: 31.5 °C")).toBeVisible() // before half past midnight: the day before's last hour
  await user.selectOptions(panel.getByLabelText("Map"), "Heat removed by cooling")
  expect(await view.findByText("Living room: 532 W")).toBeVisible()
})

test("the numbers for each room and for the year are shown with their units", async () => {
  const { user, panel } = await open({}, [job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  const row = await panel.findByRole("row", { name: /^Living room/ })
  expect(within(row).getByText("38.4 °C")).toBeVisible()
  expect(within(row).getByText("640 h")).toBeVisible()
  expect(panel.getByText(/above 30 °C while in use/)).toBeVisible()
  expect(panel.getByText("280 kWh")).toBeVisible()
  expect(panel.getByText(/10\.1 kWh for each m²/)).toBeVisible()
  expect(panel.getByRole("link", { name: "Download as CSV" })).toHaveAttribute("href", `/api/v1${JOBS}/${JOB}/outputs/hourly.csv`)
  await user.click(panel.getByText("Month by month"))
  expect(within(panel.getByRole("row", { name: /^Jun/ })).getByText("100")).toBeVisible()
  await user.click(panel.getByRole("button", { name: "Bedroom" }))
  expect(useStudio.getState().selected).toEqual(["bedroom-1"])
  expect(panel.getByLabelText("Room")).toHaveDisplayValue("Bedroom")
})

test("the chart of a year leads to its hottest days", async () => {
  const { user, panel } = await open({}, [job()])
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  await user.click(await panel.findByRole("button", { name: "Whole year" }))
  expect(panel.getByRole("img", { name: /highest hour of each day/i })).toBeVisible()
  await user.click(panel.getByRole("button", { name: /go to the hottest hour/i }))
  expect(useSun.getState()).toMatchObject({ day: expect.stringMatching(/-06-04$/), minute: 16 * 60 + 30 })
})

test("viewers can look at heat but not run it", async () => {
  const { user, panel } = await open({}, [job()], ["view"])
  await user.selectOptions(panel.getByLabelText("Study"), "Heat in rooms")
  expect(await panel.findByRole("button", { name: /^Show/ })).toBeVisible()
  expect(panel.queryByRole("button", { name: "Calculate" })).not.toBeInTheDocument()
})

test("an hour is found on the clock on the wall, in the weather's own year", () => {
  const at = (day: string, minute: number, start = "2025-01-01T00:30:00+05:30") => hourOf({ ...hourly("x", ""), start }, day, minute)
  expect(at("2026-01-01", 30)).toBe(0)
  expect(at("2026-01-01", 89)).toBe(0)
  expect(at("2026-01-02", 30)).toBe(24)
  expect(at("2026-01-01", 0)).toBe(8759) // the year is taken as a circle
  expect(at("2028-02-29", 60)).toBe(at("2026-02-28", 60)) // the weather has no 29 February
  expect(at("2026-01-01", 0, "2024-12-31T23:45:00+05:45")).toBe(0)
  expect(at("2026-12-31", 1439, "2025-01-01T00:00:00+00:00")).toBe(8759)
})

test("one scale covers every room and hour, so that hours can be compared", () => {
  const file = hourly("operative_temperature", "°C")
  file.rooms[1]!.values[8000] = 95
  file.rooms[0]!.values[7000] = -5
  const { stops } = roomScale(file)
  expect(stops[0]).toBeLessThanOrEqual(-5)
  expect(stops[4]).toBeGreaterThanOrEqual(95)
  expect(roomScale(hourly("relative_humidity", "%")).stops).toEqual([0, 25, 50, 75, 100])
})

test("scales have round limits that hold every value", () => {
  expect(evenStops(12.3, 38.4)).toEqual([10, 20, 30, 40, 50])
  expect(evenStops(5.6, 42.5)).toEqual([5, 15, 25, 35, 45]) // not 0 to 80, which would leave half the colours unused
  expect(evenStops(21, 29)).toEqual([21, 23, 25, 27, 29])
  expect(evenStops(0, 4210)).toEqual([0, 1500, 3000, 4500, 6000])
  expect(evenStops(0, 0)).toEqual([0, 0.1, 0.2, 0.3, 0.4])
  for (const [low, high] of [[-8, 31], [3.2, 3.3], [19.9, 51], [0, 12345]] as const) {
    const stops = evenStops(low, high)
    expect(stops[0]).toBeLessThanOrEqual(low)
    expect(stops[4]).toBeGreaterThanOrEqual(high)
  }
})
