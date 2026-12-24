import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"
import { useSun } from "./store"
import type { Actions } from "./viewport"

// jsdom has no WebGL. The real 3D view is tested in e2e/sun.spec.ts.
vi.mock("./viewport", () => ({
  default: ({ actions, result }: { actions: Actions; result: { grids: unknown[] } | null }) => (
    <div data-testid="viewport">
      <button onClick={() => actions.draw("building", [[-5, -4], [5, -4], [5, 4], [-5, 4]])}>draw building</button>
      {result && <p>{result.grids.length} surfaces shown</p>}
    </div>
  ),
}))

const DESIGN = "0199a000-0000-7000-8000-0000000000d1"
const JOB = "0199a000-0000-7000-8000-0000000000e1"
const BASE = `/projects/${PROJECT}/designs/${DESIGN}`
const JOBS = `/projects/${PROJECT}/simulations`
const scene = { ...house.scene, buildings: [], origin: { longitude: 85.14, latitude: 25.61 } }
const design = (revision = 1) => ({
  id: DESIGN, project_id: PROJECT, name: "Option A", revision, note: "", saved_by: "Asha", saved_at: "2026-12-24T10:00:00Z",
  created_at: "2026-12-24T10:00:00Z", archived_at: null, scene,
}) // prettier-ignore
const job = (changes: Partial<Schemas["SimulationOut"]> = {}): Schemas["SimulationOut"] => ({
  id: JOB, project_id: PROJECT, design_id: DESIGN, design_name: "Option A", design_revision: 1, engine: "solar", status: "completed",
  progress: 1, settings: { dates: ["2026-06-21", "2026-12-21"], cell_m: 1, step_minutes: 10 }, engine_name: "UrbanClime solar geometry",
  engine_version: "1.0 (pvlib 0.16.2)", validation: "benchmarked", assumptions: ["The sky is always clear."],
  warnings: ["1 nearby building has no recorded height, so no shadow from there is included."],
  summary: { frames: [
    { label: "2026-06-21", possible_h: 13.7, ground_mean_h: 9.25, ground_shade: [{ time: "06:05", shaded_percent: 80 }, { time: "12:05", shaded_percent: 10 }] },
    { label: "2026-12-21", possible_h: 10.4, ground_mean_h: 4.5, ground_shade: [{ time: "09:05", shaded_percent: 70 }] },
  ] },
  error: null, retry_of: null, asked_by: "Asha", created_at: "2026-12-24T10:00:00Z", started_at: null, finished_at: null,
  outputs: [{ name: "surfaces.json", size_bytes: 10, sha256: "a" }, { name: "direct_sun_hours.csv", size_bytes: 10, sha256: "b" }], ...changes,
}) // prettier-ignore
const grid = { id: "ground", kind: "ground", object_id: null, name: "Ground", origin: [0, 0, 0], u: [1, 0, 0], v: [0, 1, 0], cell_u: 1, cell_v: 1, nu: 1, nv: 1, values: [[9.25], [4.5]] }
const surfaces = { variable: "direct_sun_hours", unit: "h", period: "day", frames: ["2026-06-21", "2026-12-21"], surfaces: [grid] }
const list = (...items: Schemas["SimulationOut"][]) => ({ items, total: items.length, engines: { solar: true } })

beforeEach(() => useSun.setState(useSun.getInitialState(), true))

async function openSun(replies: Parameters<typeof start>[1] = {}, permissions: Schemas["Action"][] = ["view", "edit", "simulate"]) {
  const app = start(`/o/${ORG}/projects/${PROJECT}/designs/${DESIGN}`, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: { body: project(permissions) },
    [`GET ${BASE}`]: { body: design() },
    [`GET ${BASE}/surroundings`]: { body: { plot: null, features: [], time_zone: "Asia/Kolkata" } },
    [`GET /organizations/${ORG}/library`]: { body: { materials: [], constructions: [], defaults: { wall: "w", floor: "f", roof: "r", window: "g", door: "d" }, surfaces: {} } },
    [`GET ${JOBS}`]: { body: list() },
    [`GET ${JOBS}/${JOB}/outputs/surfaces.json`]: { body: surfaces },
    ...replies,
  })
  await app.user.click(await screen.findByRole("button", { name: "Sun and shade" }))
  return { ...app, panel: within(await screen.findByRole("region", { name: "Sun and shade" })) }
}

test("shows where the sun is, on the site's own clock", async () => {
  const { panel } = await openSun()
  fireEvent.change(panel.getByLabelText("Date"), { target: { value: "2026-06-21" } })
  const time = screen.getByRole("slider", { name: "Time of day" })
  fireEvent.change(time, { target: { value: String(12 * 60) } })
  expect(time).toHaveAttribute("aria-valuetext", expect.stringContaining("12:00"))
  expect(panel.getByText(/Sunrise 0(4:5|5:0)\d, sunset 18:4\d/)).toBeVisible()
  expect(screen.getByText(/^87° high/)).toBeVisible()
  fireEvent.change(time, { target: { value: "60" } })
  expect(screen.getByText("The sun is down")).toBeVisible()
})

test("unsaved changes are saved first, so the result belongs to a version", async () => {
  const order: string[] = []
  const { user, calls, panel } = await openSun({
    [`PUT ${BASE}`]: () => (order.push("save"), { body: design(2) }),
    [`POST ${JOBS}`]: () => (order.push("run"), { status: 201, body: job({ status: "queued", progress: 0, design_revision: 2, outputs: [] }) }),
  })
  await user.click(await screen.findByText("draw building"))
  fireEvent.change(panel.getByLabelText("Date"), { target: { value: "2026-06-21" } })
  await user.selectOptions(panel.getByLabelText("Days"), "Both solstices and equinoxes")
  await user.click(panel.getByRole("button", { name: "Save and calculate" }))
  await waitFor(() => expect(order).toEqual(["save", "run"]))
  expect(calls.find((c) => c.key === `POST ${JOBS}`)!.body).toEqual({
    design_id: DESIGN,
    settings: { engine: "solar", dates: ["2026-03-20", "2026-06-21", "2026-09-22", "2026-12-21"], step_minutes: 10, cell_m: 1, ground_margin_m: 0, include_surroundings: true },
  })
})

test("a finished result says what it is, where it came from and what was left out", async () => {
  const { user, panel } = await openSun({ [`GET ${JOBS}`]: { body: list(job()) } })
  await user.click(await panel.findByRole("button", { name: /^Show/ }))
  expect(await screen.findByText("1 surfaces shown")).toBeVisible()
  const legend = within(screen.getByRole("figure", { name: "Hours of direct sun" }))
  for (const text of [/hours in the day/i, /21 Jun 2026/, /1 m cells/, /UrbanClime solar geometry 1\.0/, /not daylight/i]) {
    expect(legend.getByText(text)).toBeVisible()
  }
  expect(panel.getByText(/no recorded height/)).toBeVisible()
  expect(panel.getByText("9.3 h")).toBeVisible()
  expect(panel.getByRole("link", { name: "Download as CSV" })).toHaveAttribute("href", `/api/v1${JOBS}/${JOB}/outputs/direct_sun_hours.csv`)
  await user.click(panel.getByRole("button", { name: "21 Dec 2026" }))
  expect(legend.getByText(/21 Dec 2026/)).toBeVisible()
  expect(panel.getByText("4.5 h")).toBeVisible()
  expect(screen.queryByText(/design has changed since/i)).not.toBeInTheDocument()
  await user.click(screen.getByText("draw building"))
  expect(screen.getByText(/design has changed since/i)).toBeVisible()
})

test("a running simulation shows its progress and can be cancelled", async () => {
  let status: Schemas["JobStatus"] = "running"
  const { user, panel } = await openSun({
    [`GET ${JOBS}`]: () => ({ body: list(job({ status, progress: 0.4, outputs: [] })) }),
    [`POST ${JOBS}/${JOB}/cancel`]: () => ((status = "cancelled"), { body: job({ status, outputs: [] }) }),
  })
  expect(await panel.findByText("Running, 40%")).toBeVisible()
  expect(panel.queryByRole("button", { name: /^Show/ })).not.toBeInTheDocument()
  await user.click(panel.getByRole("button", { name: "Cancel" }))
  expect(await panel.findByText("Cancelled")).toBeVisible()
})

test("a failed simulation gives its reason and shows no numbers", async () => {
  const failed = job({ status: "failed", error: "That is too fine for a site this size. Choose a larger cell.", summary: {}, outputs: [] })
  const { user, calls, panel } = await openSun({
    [`GET ${JOBS}`]: { body: list(failed) },
    [`POST ${JOBS}/${JOB}/retry`]: { status: 201, body: job({ id: "0199a000-0000-7000-8000-0000000000e2", status: "queued" }) },
  })
  expect(await panel.findByText(/Choose a larger cell/)).toBeVisible()
  expect(panel.queryByRole("button", { name: /^Show/ })).not.toBeInTheDocument()
  await user.click(panel.getByRole("button", { name: "Run again" }))
  await waitFor(() => expect(calls.some((c) => c.key.endsWith("/retry"))).toBe(true))
})

test("people are told when nothing is there to run a waiting simulation", async () => {
  const waiting = { ...list(job({ status: "queued", progress: 0, outputs: [] })), engines: { solar: false } }
  const { panel } = await openSun({ [`GET ${JOBS}`]: { body: waiting } })
  expect(await panel.findByText(/worker isn't running/)).toBeVisible()
})

test("viewers can look at results but not run or cancel anything", async () => {
  const { panel } = await openSun({ [`GET ${JOBS}`]: { body: list(job()) } }, ["view"])
  expect(await panel.findByRole("button", { name: /^Show/ })).toBeVisible()
  for (const name of [/calculate/i, "Cancel", "Run again"]) expect(panel.queryByRole("button", { name })).not.toBeInTheDocument()
})
