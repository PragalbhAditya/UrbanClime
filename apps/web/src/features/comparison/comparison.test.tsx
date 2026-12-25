import { screen, waitFor, within } from "@testing-library/react"
import { expect, test } from "vitest"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"
import { amount, apart, best, change, standing } from "./compare"

const [A, B, C] = ["a", "b", "c"].map((n) => `0199a000-0000-7000-8000-0000000000${n}1`) as [string, string, string]
const page = `/o/${ORG}/projects/${PROJECT}/compare`
const api = `/projects/${PROJECT}/comparison`

type Study = Schemas["ComparedStudyOut"]
type Run = Schemas["ComparedRunOut"]
const run = (design_id: string, state: Run["state"], changes: Partial<Run> = {}): Run => ({
  design_id, state, job_id: state === "none" ? null : `job-${design_id}`, revision: state === "none" ? null : 2, finished_at: null, differs: [], ...changes,
}) // prettier-ignore
const study = (runs: Run[], changes: Partial<Study> = {}): Study => ({
  study: "energy", title: "Heat in rooms", runs, like: "job-like", again: false, settings: { cooling_cop: 3 }, engine_name: "EnergyPlus",
  engine_version: "26.2.0", validation: "benchmarked", ...changes,
}) // prettier-ignore
const NAMES = { [A]: "Option A", [B]: "Option B", [C]: "Option C" }

test("numbers are written with as many digits as they deserve", () => {
  expect(amount(12345.6, "kWh a year")).toBe("12,346 kWh a year")
  expect(amount(28.14, "kWh/m² a year")).toBe("28.1 kWh/m² a year")
  expect(amount(0, "%")).toBe("0 %")
  expect(amount(3, "")).toBe("3")
})

test("the best is marked only when one really is better", () => {
  expect(best({ better: "less", values: [100, 80, 120] })).toEqual([1])
  expect(best({ better: "more", values: [100, 80, null] })).toEqual([0])
  expect(best({ better: "less", values: [100, 100.5] })).toEqual([]) // the same, within 1 %
  expect(best({ better: "less", values: [80, 100, 80.1] })).toEqual([0, 2])
  expect(best({ better: null, values: [1, 2] })).toEqual([])
  expect(best({ better: "less", values: [1, null] })).toEqual([])
})

test("a change is told against the first design, in the unit that makes sense", () => {
  expect(change(80, 100, "kWh a year")).toBe("20 % less")
  expect(change(150, 100, "kWh a year")).toBe("50 % more")
  expect(change(38.2, 36, "°C")).toBe("2.2 °C more")
  expect(change(40, 55, "%")).toBe("15 points less")
  expect(change(100.4, 100, "h a year")).toBe("the same")
  expect(change(5, 0, "h a year")).toBe("5 h a year more")
  expect(change(5, null, "°C")).toBeNull()
})

test("names in the chart never lie on top of one another", () => {
  const at = (left: number, y: number) => ({ left, right: left + 100, y })
  expect(apart([at(0, 50), at(0, 50), at(20, 58)])).toEqual([50, 65, 80])
  expect(apart([at(0, 50), at(200, 50)])).toEqual([50, 50]) // side by side is fine
  expect(apart([at(0, 60), at(0, 50)])).toEqual([65, 50]) // whichever is higher stays
})

test("each study says what is missing and for whom to run it", () => {
  const ids = (runs: Run[], changes?: Partial<Study>) => standing(study(runs, changes), NAMES)
  expect(ids([run(A, "used"), run(B, "used")])).toMatchObject({ text: "Run under the same conditions for every design.", missing: [], like: "job-like" })
  expect(ids([run(A, "used"), run(B, "none")])).toMatchObject({ text: "Option B has no result yet.", missing: [B] })
  expect(ids([run(A, "older_version"), run(B, "used")]).text).toBe("Option A changed after its last result, which was for version 2.")
  expect(ids([run(A, "other_conditions", { differs: ["date", "weather"] }), run(B, "used")]).text).toBe("Option A was run with another date and weather.")
  expect(ids([run(A, "running"), run(B, "used")])).toMatchObject({ text: "Option A is running now.", missing: [] })
  expect(ids([run(A, "used"), run(B, "none")], { again: true }).missing).toEqual([A, B])
  expect(ids([run(A, "none"), run(B, "none")], { like: null })).toMatchObject({ missing: [], like: null })
  // Runs from before conditions were recorded can't be compared, but their settings can be used again.
  const old = { differs: ["run before conditions were recorded"] }
  expect(ids([run(A, "other_conditions", old), run(B, "none")], { like: null })).toMatchObject({ missing: [A, B], like: `job-${A}` })
})

const amounts: Schemas["Amounts"] = {
  items: [{ key: "roof-1", name: "Concrete roof, 150 mm", unit: "m²", amount: 32 }, { key: "tree", name: "Tree", unit: "each", amount: 2 }],
  floor_m2: 32, footprint_m2: 32, plot_m2: 1000, coverage_percent: 3.2, outside_m2: 0, floor_area_ratio: 0.032, green_m2: 0, green_percent: 0, trees: 2,
  smallest_room: null, narrowest_room: null, narrowest_door: null,
} // prettier-ignore

const compared = (changes: Partial<Schemas["DesignsComparedOut"]> = {}): Schemas["DesignsComparedOut"] => ({
  designs: [A, B].map((id) => ({
    id, name: NAMES[id]!, revision: 2, amounts, cost: { build: null, missing: ["Tree"], upkeep: null }, limits: [], beaten_by: id === A ? [B] : [],
  })),
  studies: [
    study([run(A, "used"), run(B, "used")]),
    study([run(A, "used"), run(B, "none")], { study: "outdoor", title: "Heat outdoors", like: "job-out" }),
    study([run(A, "none"), run(B, "none")], { study: "daylight", title: "Daylight through a year", like: null }),
  ],
  measures: [
    { key: "floor_m2", label: "Floor area", unit: "m²", better: null, study: null, values: [32, 32] },
    { key: "coverage_percent", label: "Share of the plot built on", unit: "%", better: null, study: null, values: [3.2, 1.6] },
    { key: "hot_hours", label: "Time too hot in rooms people use", unit: "h a year", better: "less", study: "energy", values: [1000, 800] },
    { key: "electricity_kwh_m2", label: "Electricity for each m² of floor", unit: "kWh/m² a year", better: "less", study: "energy", values: [30, 28] },
    { key: "strong_heat_h", label: "Time of strong heat stress outdoors", unit: "h a day", better: "less", study: "outdoor", values: [9, null] },
    { key: "build_cost", label: "Construction cost", unit: "INR", better: "less", study: null, values: [null, null] },
  ],
  goals: ["electricity_kwh_m2", "hot_hours"],
  settings: { currency: "INR", electricity_price: null, prices: { "roof-1": { build: 900, upkeep: null }, gone: { build: 5, upkeep: null } }, limits: {} as Schemas["Limits"] },
  ...changes,
}) // prettier-ignore

const design = (id: string, name: string, archived_at: string | null = null) => ({
  id, project_id: PROJECT, name, revision: 2, note: "", saved_by: null, saved_at: "2026-12-25T00:00:00Z", created_at: `2026-12-2${id === A ? 1 : 2}T00:00:00Z`, archived_at,
}) // prettier-ignore
const PLOT = { type: "Polygon", coordinates: [[[-20, -10], [20, -10], [20, 10], [-20, 10], [-20, -10]]] }
const scene = { schema_version: 1, origin: { longitude: 85, latitude: 25 }, buildings: [], objects: [] }
const advice: Schemas["SuggestionOut"] = {
  key: "insulate_roof", title: "Insulate the roof", why: "The slab passes heat on.", expect: "Cooler rooms.", trade_off: "Costs more.",
  confidence: "well_known", evidence: ["32 m² of roof lets through 3.05 W/(m²K)."], objects: ["living-1"], can_make: true, cost_change: null,
} // prettier-ignore

const replies = (answer = compared(), permissions?: Schemas["Action"][]) => ({
  "GET /auth/me": { body: me() },
  [`GET /projects/${PROJECT}`]: { body: project(permissions) },
  [`GET /projects/${PROJECT}/designs`]: { body: { items: [design(B, "Option B"), design(A, "Option A"), design(C, "Old idea", "2026-12-24T00:00:00Z")], total: 3 } },
  ...Object.fromEntries([A, B].flatMap((id) => [
    [`GET /projects/${PROJECT}/designs/${id}`, { body: { ...design(id, NAMES[id]!), scene } }],
    [`GET /projects/${PROJECT}/designs/${id}/surroundings`, { body: { plot: PLOT, features: [], time_zone: "UTC" } }],
    [`GET /projects/${PROJECT}/designs/${id}/suggestions`, { body: { revision: 2, items: id === A ? [advice] : [] } }],
  ])),
  [`GET ${api}`]: { body: answer },
}) // prettier-ignore

test("designs stand side by side, with the difference from the first", async () => {
  const { calls } = start(page, replies())
  const table = await screen.findByRole("table", { name: "Designs compared" })
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Option A"), expect.stringContaining("Option B")]))
  const plan = await within(table).findByRole("img", { name: "Plan of Option A" })
  expect(plan.getAttribute("viewBox")).toBe("-21.6 -11.6 43.2 23.2") // the plot and a little around it
  const row = within(table).getByRole("row", { name: /Time too hot/ })
  expect(row).toHaveTextContent("1,000 h a year")
  expect(within(row).getAllByRole("cell")[1]).toHaveTextContent("800 h a year20 % less, the best")
  expect(within(table).getByRole("row", { name: /Construction cost/ })).toHaveTextContent("Not known")
  // Archived designs are left out, and the oldest comes first.
  const asked = calls.find((r) => r.key === `GET ${api}`)!
  expect(asked.search.getAll("design")).toEqual([A, B])
})

test("a building that isn't on the plot is pointed out", async () => {
  const answer = compared()
  answer.designs[1]!.amounts = { ...amounts, coverage_percent: 1.6, outside_m2: 16 }
  start(page, replies(answer))
  const cells = within(await screen.findByRole("row", { name: /Share of the plot built on/ })).getAllByRole("cell")
  expect(cells[0]).toHaveTextContent(/^3.2 %$/)
  expect(cells[1]).toHaveTextContent("16 m² stands outside the plot")
})

test("a study that is missing for one design can be run for it with the same settings", async () => {
  const { calls } = start(page, { ...replies(), [`POST ${api}/runs`]: { status: 201, body: [] } })
  const table = await screen.findByRole("table", { name: "Designs compared" })
  expect(table).toHaveTextContent("Option B has no result yet.")
  expect(table).toHaveTextContent("Nobody has run this study yet.")
  screen.getByRole("button", { name: "Run heat outdoors for Option B" }).click()
  await waitFor(() => expect(calls.find((r) => r.key.startsWith("POST"))?.body).toEqual({ like: "job-out", design_ids: [B] }))
})

test("which design to choose follows from the goals", async () => {
  const { calls } = start(page, replies())
  const choice = await screen.findByRole("region", { name: "Which to choose" })
  expect(choice).toHaveTextContent("Option AOption B does at least as well on every goal and better on one or more.")
  expect(choice).toHaveTextContent("Option BNone of the others beats it.")
  expect(within(choice).getByRole("checkbox", { name: "Time too hot in rooms people use" })).toBeChecked()
  within(choice).getByRole("checkbox", { name: "Time too hot in rooms people use" }).click()
  await waitFor(() => expect(calls.at(-1)?.search.getAll("goal")).toEqual(["electricity_kwh_m2"]))
  expect(within(choice).queryByRole("checkbox", { name: "Floor area" })).toBeNull() // more isn't better or worse
})

test("one goal always stays", async () => {
  start(page, replies(compared({ goals: ["hot_hours"] })))
  const choice = await screen.findByRole("region", { name: "Which to choose" })
  expect(within(choice).getByRole("checkbox", { name: "Time too hot in rooms people use" })).toBeDisabled()
  expect(within(choice).getByRole("checkbox", { name: "Electricity for each m² of floor" })).toBeEnabled()
})

test("three designs are also shown on two goals at once", async () => {
  const answer = compared()
  answer.designs.push({ ...answer.designs[1]!, id: C, name: "Option C", beaten_by: null })
  for (const m of answer.measures) m.values.push(m.key === "hot_hours" ? 900 : m.key === "electricity_kwh_m2" ? 25 : null)
  for (const s of answer.studies) s.runs.push(run(C, "used"))
  answer.designs[2]!.beaten_by = []
  const { user } = start(page, replies(answer))
  const names = /^Electricity for each m² of floor against Time too hot in rooms people use. Option A: 30 kWh\/m² a year, 1,000 h a year/
  const choice = await screen.findByRole("region", { name: "Which to choose" })
  expect(within(choice).getByRole("img", { name: names })).toBeVisible()
  expect(choice).toHaveTextContent("Better is towards the lower left.")
  await user.selectOptions(within(choice).getByLabelText("Across"), "Electricity for each m² of floor")
  expect(within(choice).getByRole("img", { name: /^Time too hot in rooms people use against Electricity/ })).toBeVisible()
})

test("a design that breaks a limit says so", async () => {
  const answer = compared()
  answer.designs[0]!.limits = [
    { key: "room_m2", label: "Smallest room at least", limit: 9.5, value: 8, where: "Bedroom", kept: false },
    { key: "budget", label: "Construction cost at most", limit: 100, value: null, where: "", kept: null },
  ]
  start(page, replies(answer))
  const table = await screen.findByRole("table", { name: "Designs compared" })
  const row = within(table).getByRole("row", { name: /Your limits/ })
  expect(row).toHaveTextContent("Smallest room at least 9.5: it is 8 in Bedroom")
  expect(row).toHaveTextContent("Construction cost at most 100: not known")
})

test("advice is told apart from results and can become a design", async () => {
  const made = { ...design(C, "Option A, insulated roof"), archived_at: null, scene }
  const { calls } = start(page, { ...replies(), [`POST /projects/${PROJECT}/designs/${A}/suggestions/insulate_roof`]: { status: 201, body: made } })
  const part = await screen.findByRole("region", { name: "What to try next" })
  const one = await within(part).findByRole("article", { name: "Insulate the roof" })
  expect(part).toHaveTextContent("These are rules, not results.")
  for (const text of ["The slab passes heat on.", "Cooler rooms.", "Costs more.", "32 m² of roof"]) expect(one).toHaveTextContent(text)
  within(one).getByRole("button", { name: "Make this design" }).click()
  await waitFor(() => expect(calls.some((r) => r.key.startsWith("POST"))).toBe(true))
  await waitFor(() => expect(calls.filter((r) => r.key === `GET ${api}`).at(-1)?.search.getAll("design")).toEqual([A, B, C]))
})

test("prices are the user's own, and those not on screen are kept", async () => {
  const { calls, user } = start(page, { ...replies(), [`PUT ${api}/settings`]: { body: compared().settings } })
  await user.click(await screen.findByRole("button", { name: "Prices and limits" }))
  const form = await screen.findByRole("dialog")
  expect(within(form).getByLabelText("Concrete roof, 150 mm, to build")).toHaveValue(900)
  await user.type(within(form).getByLabelText("Tree, to build"), "1500")
  await user.type(within(form).getByLabelText("Tree, each year"), "200")
  await user.type(within(form).getByLabelText("Electricity, for one kWh"), "8.5")
  await user.type(within(form).getByLabelText("Smallest room, at least (m²)"), "9.5")
  await user.click(within(form).getByRole("button", { name: "Save" }))
  await waitFor(() => expect(calls.find((r) => r.key.startsWith("PUT"))?.body).toEqual({
    currency: "INR", electricity_price: 8.5, limits: { room_m2: 9.5 },
    prices: { "roof-1": { build: 900 }, tree: { build: 1500, upkeep: 200 }, gone: { build: 5 } },
  })) // prettier-ignore
})

test("someone who may only look sees no buttons that change things", async () => {
  start(page, replies(compared(), ["view"]))
  await screen.findByRole("article", { name: "Insulate the roof" })
  for (const name of [/^Run /, "Make this design", "Prices and limits"]) expect(screen.queryByRole("button", { name })).toBeNull()
})
