import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"
import { useStudio, useSun } from "./store"

vi.mock("./viewport", () => ({
  default: ({ result }: { result: { grids: { name: string }[]; read: (v: number) => string } | null }) => (
    <div data-testid="viewport">{result && <p>{`${result.grids.map((g) => g.name).join()}: ${result.read(80)}`}</p>}</div>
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
const rooms = (more: object) => [
  { room_id: "living-1", name: "Living room", storey: "Ground floor", area_m2: 17.7, mean_lux: 496.2, reach_m: 3.75, ...more },
  { room_id: "bedroom-1", name: "Bedroom", storey: "Ground floor", area_m2: 10.2, mean_lux: 0.3, reach_m: null, ...more, sda_percent: 0, glare_probability: null },
] // prettier-ignore
const job = (settings: object, summary: object): Schemas["SimulationOut"] => ({
  id: JOB, project_id: PROJECT, design_id: DESIGN, design_name: "Option A", design_revision: 1, engine: "daylight", status: "completed", progress: 1,
  settings: { cell_m: 0.5, ...settings }, engine_name: "Radiance", engine_version: "Radiance 6.1", validation: "benchmarked", assumptions: ["Blinds are open."],
  warnings: ["Bedroom has no window to the outside."], summary: summary as Record<string, never>, error: null, retry_of: null, asked_by: "Asha",
  created_at: "2026-12-24T10:00:00Z", started_at: null, finished_at: null, outputs: [{ name: "surfaces.json", size_bytes: 1, sha256: "a" }, { name: "daylight.csv", size_bytes: 1, sha256: "b" }],
}) // prettier-ignore
const surfaces = (variable: string, frames: string[]) => ({
  variable, unit: "", period: "", frames,
  surfaces: ["living-1", "bedroom-1"].map((id) => ({ id: `${id}@plane`, kind: "workplane", object_id: id, name: id, origin: [0, 0, 0.8], u: [1, 0, 0], v: [0, 1, 0], cell_u: 1, cell_v: 1, nu: 1, nv: 1, values: frames.map(() => [500]) })),
}) // prettier-ignore

beforeEach(() => useSun.setState(useSun.getInitialState(), true))

async function open(replies: Parameters<typeof start>[1] = {}, jobs: Schemas["SimulationOut"][] = []) {
  const app = start(`/o/${ORG}/projects/${PROJECT}/designs/${DESIGN}`, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: { body: project(["view", "edit", "simulate"]) },
    [`GET ${BASE}`]: { body: design },
    [`GET ${BASE}/surroundings`]: { body: { plot: null, features: [], time_zone: "Asia/Kolkata" } },
    [`GET /organizations/${ORG}/library`]: { body: { materials: [], constructions: [], defaults: { wall: "w", floor: "f", roof: "r", window: "g", door: "d" }, surfaces: {} } },
    [`GET ${JOBS}`]: { body: { items: jobs, total: jobs.length, engines: { solar: true, daylight: true } } },
    [`GET /projects/${PROJECT}/weather`]: { body: { items: [], total: 0 } },
    [`GET /projects/${PROJECT}/files`]: { body: { items: [], total: 0 } },
    [`POST ${JOBS}`]: { status: 201, body: job({}, {}) },
    ...replies,
  })
  await app.user.click(await screen.findByRole("button", { name: "Analyse" }))
  const panel = within(await screen.findByRole("region", { name: "Analysis" }))
  await app.user.selectOptions(panel.getByLabelText("Study"), "Daylight in rooms")
  return { ...app, panel, sent: () => app.calls.find((c) => c.key === `POST ${JOBS}`)?.body as { settings: Record<string, unknown> } }
}

test("one moment is calculated for the date, time and room chosen", async () => {
  const { user, panel, sent } = await open()
  fireEvent.change(panel.getByLabelText("Date"), { target: { value: "2026-06-21" } })
  fireEvent.change(panel.getByLabelText("Time on 21 Jun 2026"), { target: { value: "10:30" } })
  expect(panel.getByLabelText("Where")).toHaveDisplayValue("Ground floor, all 2 rooms")
  await user.selectOptions(panel.getByLabelText("Where"), "Living room, Ground floor")
  await user.click(panel.getByLabelText("Check for glare from the window"))
  await user.click(panel.getByText("Light reflected by surfaces"))
  await user.clear(panel.getByLabelText("Walls (%)"))
  await user.type(panel.getByLabelText("Walls (%)"), "80{Tab}")
  await user.click(panel.getByRole("button", { name: "Calculate" }))
  await waitFor(() => expect(sent()).toBeDefined())
  expect(sent().settings).toMatchObject({ engine: "daylight", mode: "moment", room_ids: ["living-1"], date: "2026-06-21", time: "10:30", sky: "clear", glare: true, reflectance: { wall: 0.8, ceiling: 0.7 } })
  expect(sent().settings).not.toHaveProperty("weather_id")
})

test("a year needs weather, which can be fetched on the spot", async () => {
  let kept: object[] = []
  const { user, panel, sent, calls } = await open({
    [`GET /projects/${PROJECT}/weather`]: () => ({ body: { items: kept, total: kept.length } }),
    [`POST /projects/${PROJECT}/weather`]: () => ((kept = [weather]), { status: 201, body: weather }),
  })
  await user.selectOptions(panel.getByLabelText("When"), "Working hours of a year")
  expect(panel.getByRole("button", { name: "Calculate" })).toBeDisabled()
  await user.click(await panel.findByRole("button", { name: "Get it" }))
  expect(await panel.findByText("Modelled, not measured at the site.")).toBeVisible()
  expect(calls.find((c) => c.key === `POST /projects/${PROJECT}/weather`)!.body).toEqual({ source: "nasa_power", year: new Date().getFullYear() - 1 })
  await user.click(panel.getByRole("button", { name: "Calculate" }))
  await waitFor(() => expect(sent()).toBeDefined())
  expect(sent().settings).toMatchObject({ mode: "year", weather_id: WEATHER, occupied_from: 8, occupied_to: 18 })
  expect(sent().settings).not.toHaveProperty("date")
})

test("a year's result names its measures, weather and hours, and opens the storey it is about", async () => {
  const year = job(
    { mode: "year", weather_id: WEATHER, occupied_from: 8, occupied_to: 18 },
    { weather: "NASA POWER, 2025", maps: [{ file: "surfaces.json", variable: "daylight_autonomy" }, { file: "sunlight_hours.json", variable: "sunlight_hours" }], frames: [{ label: "Year", rooms: rooms({ sda_percent: 89.5, ase_percent: 9.1 }) }] },
  )
  const { user, panel } = await open(
    {
      [`GET ${JOBS}/${JOB}/outputs/surfaces.json`]: { body: surfaces("daylight_autonomy", ["Year"]) },
      [`GET ${JOBS}/${JOB}/outputs/sunlight_hours.json`]: { body: surfaces("sunlight_hours", ["Year"]) },
    },
    [year],
  )
  useStudio.getState().set({ storeyId: null })
  await user.click(await panel.findByRole("button", { name: /^Show Daylight through a year/ }))
  expect(await screen.findByText(/^living-1,bedroom-1: 80% of working hours/)).toBeVisible()
  expect(useStudio.getState().storeyId).toBe("storey-00")
  expect(useSun.getState().focus?.map((g) => g.object_id)).toEqual(["living-1", "bedroom-1"]) // the camera goes there
  expect(screen.queryByRole("slider", { name: "Time of day" })).not.toBeInTheDocument() // the sun isn't drawn indoors
  const legend = within(screen.getByRole("figure", { name: "Enough daylight to work by" }))
  expect(legend.getByText(/8:00 to 18:00 all year, NASA POWER, 2025, 0.5 m cells/)).toBeVisible()
  const row = within(panel.getByRole("row", { name: /^Living room/ }))
  expect(row.getByText("90%")).toBeVisible()
  expect(row.getByText("9%")).toBeVisible()
  expect(panel.getByText(/Bedroom has no window/)).toBeVisible()
  await user.selectOptions(panel.getByLabelText("Map"), "Strong direct sun indoors")
  expect(await screen.findByRole("figure", { name: "Strong direct sun indoors" })).toBeVisible()
  await user.click(panel.getByRole("button", { name: /^Hide/ }))
  expect(await screen.findByRole("slider", { name: "Time of day" })).toBeVisible()
  expect(useSun.getState().focus).toBeNull()
})

test("a moment's result gives lux, glare in words, and the comparison without shading", async () => {
  const frames = ["As designed", "Without overhangs and fins"].map((label, i) => ({ label, outdoor_lux: 77577, rooms: rooms({ enough_percent: 78, glare_probability: 0.32 + i * 0.1 }) }))
  const { user, panel } = await open(
    { [`GET ${JOBS}/${JOB}/outputs/surfaces.json`]: { body: surfaces("daylight_illuminance", frames.map((f) => f.label)) } },
    [job({ mode: "moment", date: "2026-06-21", time: "10:00", sky: "clear" }, { maps: [{ file: "surfaces.json", variable: "daylight_illuminance" }], frames })],
  )
  await user.click(await panel.findByRole("button", { name: /^Show Daylight, 21 Jun 2026 at 10:00/ }))
  const legend = within(await screen.findByRole("figure", { name: "Daylight" }))
  expect(legend.getByText(/21 Jun 2026 at 10:00, clear sky, as designed/)).toBeVisible()
  expect(panel.getByText("496 lx")).toBeVisible()
  expect(panel.getByText("Hard to notice")).toBeVisible()
  await user.click(panel.getByRole("button", { name: "Without overhangs and fins" }))
  expect(panel.getByText("Disturbing")).toBeVisible()
  expect(legend.getByText(/without overhangs and fins/)).toBeVisible()
})
