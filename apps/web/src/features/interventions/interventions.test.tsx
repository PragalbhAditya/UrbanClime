import { screen, waitFor, within } from "@testing-library/react"
import { expect, test, vi } from "vitest"
import type { Schemas } from "@/services/api"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"
import { amountOf, say, type Result, type Intervention } from "./interventions"

vi.mock("@/features/monitoring/station-map", () => ({
  default: (props: { onPlace?: (at: [number, number]) => void }) =>
    props.onPlace ? <button type="button" onClick={() => props.onPlace!([85.15, 25.62])}>click on the map</button> : <div data-testid="map" />,
}))

const [YARD, STREET, HALL, TREES, OLD, NEW] = ["a1", "a2", "a3", "c1", "b1", "b2"].map((end) => `0199a000-0000-7000-8000-0000000000${end}`) as [string, string, string, string, string, string]
const page = `/o/${ORG}/projects/${PROJECT}/interventions`
const base = `/projects/${PROJECT}/interventions`

const station = (id: string, name: string, placement: Schemas["Placement"] = "outdoors") =>
  ({ id, name, placement, latitude: 25.6175, longitude: 85.1435, state: "online", latest: [], problems: [], offsets: {}, zone: "Asia/Kolkata" }) as unknown as Schemas["DeviceOut"]

const trees: Intervention = {
  id: TREES, name: "Neem trees in the yard", kind: "tree_planting", latitude: 25.6171, longitude: 85.1432, note: "Twelve trees, 3 m tall.",
  before_from: "2026-03-01", works_from: "2026-04-01", works_to: "2026-04-03", after_to: null, variable: "air_temperature", measure: "mean",
  treated: [YARD], control: [STREET], prediction: { source: "entered", change: -2, basis: "The nursery's estimate" }, cost: 60000, yearly_saving: 9000, yearly_upkeep: 3000,
  created_at: "2026-04-01T00:00:00Z", updated_at: "2026-04-01T00:00:00Z",
} // prettier-ignore

const measured: Result = {
  verdict: "clear", variable: "air_temperature", unit: "°C", zone: "Asia/Kolkata",
  before: { first: "2026-03-01", last: "2026-03-31", days: 30 }, after: { first: "2026-04-04", last: "2026-05-03", days: 29 },
  measures: [
    { measure: "mean", treated_before: 30, treated_after: 32.5, control_before: 30.1, control_after: 34.1, change: -1.5, low: -1.8, high: -1.2, drift: 0.7 },
    { measure: "hottest", treated_before: 36, treated_after: 38, control_before: 36, control_after: 40, change: -2, low: -2.6, high: -1.4, drift: 0.9 },
    { measure: "coolest", treated_before: 24, treated_after: 28, control_before: 24, control_after: 28, change: 0, low: -0.3, high: 0.3, drift: 0.9 },
  ],
  placebo: { change: 0.1, low: -0.2, high: 0.4 },
  days: [
    { date: "2026-03-30", treated: 30, control: 30.1 }, { date: "2026-03-31", treated: 30.4, control: 30.5 },
    { date: "2026-04-04", treated: 32, control: 33.5 }, { date: "2026-04-05", treated: 32.6, control: 34.2 },
  ],
  stations: [{ id: YARD, name: "Yard", control: false, days: 60 }, { id: STREET, name: "Street", control: true, days: 59 }],
  environment: [{ variable: "air_temperature", unit: "°C", before: 30.1, after: 34.1 }],
  predicted: { change: -2, source: "The nursery's estimate" },
  finance: { currency: "INR", cost: 60000, yearly_saving: 9000, yearly_upkeep: 3000, payback_years: 10, cost_per_degree: 40000 },
  warnings: ["The control was 4.0 °C warmer after than before. An intervention can work differently in other weather."],
  limits: ["The change holds for the days that were measured."], method: "Difference in differences of daily values.",
} // prettier-ignore

const replies = (items: Intervention[], result: Partial<Result> = {}, permissions?: Schemas["Action"][], stations = [station(YARD, "Yard"), station(STREET, "Street")]) => ({
  "GET /auth/me": { body: me() },
  [`GET /projects/${PROJECT}`]: { body: project(permissions) },
  [`GET /projects/${PROJECT}/site`]: { body: null },
  [`GET /projects/${PROJECT}/devices`]: { body: { items: stations, total: stations.length } },
  [`GET /projects/${PROJECT}/simulations`]: { body: NOTHING },
  [`GET ${base}`]: { body: { items, total: items.length } },
  [`GET ${base}/${TREES}/result`]: { body: { ...measured, ...result } },
})

test("what was measured comes first, with its interval, and the prediction stays a prediction", async () => {
  start(page, replies([trees]))
  expect(await screen.findByRole("heading", { name: "Neem trees in the yard" })).toBeVisible()
  expect(await screen.findByRole("heading", { name: "Measured: 1.5 °C cooler" })).toBeVisible()
  expect(screen.getByText(/95% interval runs from 1.2 to 1.8 °C lower/)).toBeVisible()
  expect(screen.getByRole("img", { name: /Daily average of air temperature/ })).toBeVisible()
  expect(within(screen.getByRole("img", { name: /Daily average/ })).getByText("Works")).toBeVisible()
  expect(screen.getByText(/Works, 1 to 3 April 2026/)).toBeVisible()

  const prediction = screen.getByRole("region", { name: "Predicted beforehand" })
  expect(prediction).toHaveTextContent("2 °C cooler")
  expect(prediction).toHaveTextContent("The nursery's estimate")
  expect(prediction).toHaveTextContent("It isn't a measurement")

  const table = screen.getByRole("table", { name: /How each day changed/ })
  const [, chosen, hottest] = within(table).getAllByRole("row")
  expect(chosen).toHaveTextContent(/Average.*chosen beforehand.*30 to 32.5.*30.1 to 34.1.*−1.5.*−1.8 to −1.2.*0.7/)
  expect(hottest).toHaveTextContent(/Hottest hour/)
  expect(hottest).not.toHaveTextContent("chosen beforehand")

  expect(screen.getByText(/The control was 4.0 °C warmer/)).toBeVisible()
  const money = screen.getByRole("region", { name: "Money" })
  expect(money).toHaveTextContent("10 years")
  expect(money).toHaveTextContent("INR 40,000")
  expect(money).toHaveTextContent(/your own numbers/)
})

test.each([
  ["small", { change: -0.4, low: -0.6, high: -0.2 }, "Too small to tell", /0.7 °C/],
  ["unclear", { change: -0.2, low: -0.6, high: 0.2 }, "No clear change", /from 0.6 °C lower to 0.2 °C higher/],
  ["no_control", { change: 2.5, low: null, high: null }, "No control to compare with", /can't be told apart/],
  ["already_moving", { change: -1.5, low: -1.8, high: -1.2 }, "The places were already drifting apart", /before the works/i],
  ["too_few_days", { change: null, low: null, high: null }, "Not enough days yet", /needs 14 days.*30 before the works and 4 after/],
] as const)("a result that is %s never claims an effect", (verdict, main, title, text) => {
  const found = say({ ...measured, verdict, after: { ...measured.after, days: 4 }, measures: [{ ...measured.measures[0]!, ...main }] })
  expect(found.title).toBe(title)
  expect(found.text).toMatch(text)
  expect(`${found.title} ${found.text}`).not.toMatch(/cooler|warmer|Measured:/)
})

test("readings that never vary aren't blamed on a missing control", () => {
  const found = say({ ...measured, verdict: "unclear", measures: [{ ...measured.measures[0]!, low: null, high: null }] })
  expect(found.title).toBe("No clear change")
  expect(found.text).toMatch(/never vary/)
})

test("a change of nothing isn't called lower or higher", () => {
  const found = say({ ...measured, verdict: "unclear", measures: [{ ...measured.measures[0]!, change: 0.02, low: -0.3, high: 0.34 }] })
  expect(found.text).toMatch(/^Set against the control, the daily average of air temperature is the same after the works/)
})

test("temperatures are cooler or warmer, other quantities lower or higher", () => {
  expect(amountOf(-1.5, "°C")).toBe("1.5 °C cooler")
  expect(amountOf(0.94, "°C")).toBe("0.9 °C warmer")
  expect(amountOf(-3, "%")).toBe("3 % lower")
  expect(amountOf(0.04, "°C")).toBe("no different")
})

test("without measured days there is no chart, and a prediction without a match says so", async () => {
  start(page, replies([trees], {
    verdict: "too_few_days", days: [], placebo: null, warnings: [], finance: null, environment: [],
    after: { first: "2026-04-04", last: "2026-04-04", days: 0 },
    measures: measured.measures.map((m) => ({ ...m, treated_before: null, treated_after: null, control_before: null, control_after: null, change: null, low: null, high: null })),
    predicted: { change: null, source: "The difference between two simulations of Hall" },
  }))
  expect(await screen.findByRole("heading", { name: "Not enough days yet" })).toBeVisible()
  expect(screen.queryByRole("img", { name: /Daily average/ })).not.toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "Money" })).not.toBeInTheDocument()
  expect(screen.getByRole("region", { name: "Predicted beforehand" })).toHaveTextContent(/Not known until there are measured days/)
})

test("an intervention is recorded with its stations and dates", async () => {
  let items: Intervention[] = []
  const { calls, user } = start(page, {
    ...replies([]),
    [`GET ${base}`]: () => ({ body: { items, total: items.length } }),
    [`POST ${base}`]: () => ((items = [trees]), { status: 201, body: trees }),
  })
  await user.click(await screen.findByRole("button", { name: "Add intervention" }))
  await user.type(screen.getByLabelText("Name"), "Neem trees")
  await user.selectOptions(screen.getByLabelText("What was done"), "Trees planted")
  await user.click(await screen.findByRole("button", { name: "click on the map" }))
  await user.type(screen.getByLabelText("Measuring began"), "2026-03-01")
  await user.type(screen.getByLabelText("Works began"), "2026-04-01")
  await user.type(screen.getByLabelText("Works ended"), "2026-04-03")
  await user.selectOptions(screen.getByLabelText("Yard"), "At the intervention")
  await user.selectOptions(screen.getByLabelText("Street"), "Control, nothing changed there")
  await user.selectOptions(screen.getByLabelText("Of each day"), "Hottest hour")
  await user.click(screen.getByText("Prediction and money"))
  await user.type(screen.getByLabelText("Predicted change (°C)"), "-1.2")
  await user.type(screen.getByLabelText("Where the prediction is from"), "A published study")
  await user.type(screen.getByLabelText("Cost"), "60000")
  await user.click(screen.getByRole("button", { name: "Save intervention" }))
  await waitFor(() => expect(calls.find((c) => c.key === `POST ${base}`)?.body).toEqual({
    name: "Neem trees", kind: "tree_planting", latitude: 25.62, longitude: 85.15, note: "",
    before_from: "2026-03-01", works_from: "2026-04-01", works_to: "2026-04-03", after_to: null,
    variable: "air_temperature", measure: "hottest", treated: [YARD], control: [STREET],
    prediction: { source: "entered", change: -1.2, basis: "A published study" }, cost: 60000, yearly_saving: null, yearly_upkeep: null,
  })) // prettier-ignore
  expect(await screen.findByRole("heading", { name: "Neem trees in the yard" })).toBeVisible()
})

test("without a station at the intervention nothing is sent", async () => {
  const { calls, user } = start(page, replies([]))
  await user.click(await screen.findByRole("button", { name: "Add intervention" }))
  await user.type(screen.getByLabelText("Name"), "Neem trees")
  await user.click(await screen.findByRole("button", { name: "click on the map" }))
  for (const [label, date] of [["Measuring began", "2026-03-01"], ["Works began", "2026-04-01"], ["Works ended", "2026-04-03"]] as const) await user.type(screen.getByLabelText(label), date)
  await user.click(screen.getByRole("button", { name: "Save intervention" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Choose at least one station")
  expect(calls.some((c) => c.key.startsWith("POST"))).toBe(false)
})

test("two simulations of one room can be the prediction for a room", async () => {
  const run = (id: string, design_name: string) => ({
    id, design_name, design_revision: 1, engine: "energy", status: "completed", created_at: "2026-04-01T00:00:00Z",
    summary: { rooms: [{ room_id: "hall", name: "Hall" }] },
  }) // prettier-ignore
  const { calls, user } = start(page, {
    ...replies([{ ...trees, kind: "cool_roof", prediction: null }], {}, undefined, [station(YARD, "Yard"), station(STREET, "Street"), station(HALL, "Hall sensor", "indoors")]),
    [`GET /projects/${PROJECT}/simulations`]: { body: { items: [run(OLD, "As built"), run(NEW, "White roof")], total: 2 } },
    [`PUT ${base}/${TREES}`]: { body: trees },
  })
  await user.click(await screen.findByRole("button", { name: "Edit" }))
  expect(screen.getByLabelText("Name")).toHaveValue("Neem trees in the yard")
  expect(screen.getByLabelText("Works began")).toHaveValue("2026-04-01")
  expect(screen.getByLabelText("Yard")).toHaveDisplayValue("At the intervention")
  await user.selectOptions(screen.getByLabelText("Prediction"), "Two simulations of a room")
  await user.selectOptions(await screen.findByLabelText("Simulated without it"), OLD)
  await user.selectOptions(screen.getByLabelText("Simulated with it"), NEW)
  await user.selectOptions(screen.getByLabelText("Room"), "Hall")
  await user.click(screen.getByRole("button", { name: "Save changes" }))
  await waitFor(() => expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toMatchObject({
    kind: "cool_roof", cost: 60000, prediction: { source: "simulations", before_job_id: OLD, after_job_id: NEW, room_id: "hall" },
  })) // prettier-ignore
})

test("what the server refuses is said in the form", async () => {
  const { user } = start(page, {
    ...replies([trees]),
    [`PUT ${base}/${TREES}`]: { status: 422, body: { detail: [{ msg: "Value error, The works can't end before they start.", loc: ["body"], type: "value_error" }] } },
  })
  await user.click(await screen.findByRole("button", { name: "Edit" }))
  await user.click(screen.getByRole("button", { name: "Save changes" }))
  expect(await screen.findByRole("alert")).toHaveTextContent(/^The works can't end before they start.$/)
})

test("deleting asks first, and never asks for the result of what is gone", async () => {
  let items = [trees]
  const { calls, user } = start(page, {
    ...replies([]),
    [`GET ${base}`]: () => ({ body: { items, total: items.length } }),
    [`DELETE ${base}/${TREES}`]: () => ((items = []), { status: 204 }),
  })
  await screen.findByRole("heading", { name: "Measured: 1.5 °C cooler" })
  await user.click(screen.getByRole("button", { name: "Delete" }))
  expect(await screen.findByText(/everything they measured stay/)).toBeVisible()
  await user.click(screen.getByRole("button", { name: "Delete intervention" }))
  expect(await screen.findByText("No interventions yet")).toBeVisible()
  const keys = calls.map((c) => c.key)
  expect(keys.slice(keys.indexOf(`DELETE ${base}/${TREES}`))).not.toContain(`GET ${base}/${TREES}/result`)
})

test("a viewer reads results but can't change them", async () => {
  start(page, replies([trees], {}, ["view"]))
  expect(await screen.findByRole("heading", { name: "Measured: 1.5 °C cooler" })).toBeVisible()
  expect(screen.queryByRole("button", { name: /Add|Edit|Delete/ })).not.toBeInTheDocument()
})

test("without stations the page says what is needed first", async () => {
  start(page, replies([], {}, undefined, []))
  expect(await screen.findByText("This needs a station first")).toBeVisible()
  expect(screen.getByRole("link", { name: "Open stations" })).toHaveAttribute("href", `/o/${ORG}/projects/${PROJECT}/stations`)
  expect(screen.queryByRole("button", { name: "Add intervention" })).not.toBeInTheDocument()
})
