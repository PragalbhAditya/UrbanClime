import { screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import type { Schemas } from "@/services/api"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"
import { boxAround, cellAt, cellColor, colorOf, monthsAndYears, pixelAt, scaleOf, sizeOf, usualYears, type CellFile, type Dataset, type Summary } from "./city"

// jsdom has no WebGL and doesn't decode pictures. The real map is tested in e2e/city.spec.ts.
vi.mock("./city-map", () => ({
  default: (props: { cells?: CellFile | null; onPick?: (at: [number, number]) => void; onPoint?: (at: [number, number] | null) => void; box: number[] }) => (
    <div data-testid="city-map" data-box={props.box.join()} data-cells={props.cells?.features.length ?? 0}>
      <button type="button" onClick={() => props.onPick?.([85.107, 25.602])}>pick a point</button>
      <button type="button" onClick={() => props.onPoint?.([85.107, 25.602])}>point at it</button>
    </div>
  ),
}))
vi.mock("./picture", () => ({
  readNumbers: () => Promise.resolve({ width: 2, height: 2, values: Float32Array.from([41.26, 38, NaN, 36]) }),
  readPhoto: () => Promise.resolve(null),
  paint: () => null,
}))

const JOB = "0199a000-0000-7000-8000-0000000000c1"
const page = `/o/${ORG}/projects/${PROJECT}/city`
const maps = `/projects/${PROJECT}/heat-maps`

const cell = (id: string, lon: number, lat: number, more: object = {}): CellFile["features"][0] => ({
  type: "Feature",
  geometry: { type: "Polygon", coordinates: [[[lon - 0.0024, lat - 0.0022], [lon + 0.0024, lat - 0.0022], [lon + 0.0024, lat + 0.0022], [lon - 0.0024, lat + 0.0022], [lon - 0.0024, lat - 0.0022]]] },
  properties: {
    id, lon, lat, surface_temperature_c: 40.7, relative_temperature_c: 0.71, looks: 8, ndvi: 0.23, ndbi: 0.02, trees: 1, grass: 0, crops: 0, built: 99, bare: 0, water: 0,
    people: 7606, people_per_km2: 33014, hottest: true, most_people: true, least_green: true, priority: 3,
    change_c: -0.12, change_error_c: 0.31, change_clear: false, ...more,
  },
}) // prettier-ignore

const CELLS: CellFile = {
  type: "FeatureCollection",
  features: [
    cell("A1", 85.107, 25.602),
    cell("B1", 85.1118, 25.602, { relative_temperature_c: -3.2, surface_temperature_c: 36.8, priority: 1, hottest: false, least_green: false, change_c: 2.4, change_clear: true }),
    cell("A2", 85.107, 25.5976, { relative_temperature_c: null, surface_temperature_c: null, looks: 0, people: 0, people_per_km2: 0, priority: null, water: 100, built: 0, change_c: null, change_error_c: null }),
  ],
}

const SUMMARY: Summary = {
  area_km2: 430.8, cells: 1870, cell_m: 480, years: [2024, 2026], passes: 8, first_pass: "2024-03-05", last_pass: "2026-05-22", local_time: "10:18",
  typical_land_c: 40, coolest_5_c: -4.2, hottest_5_c: 5.6, uncertainty_k: 2.2, people: 2873970,
  exposure: [{ from_c: null, to_c: null, people: 2569 }, { from_c: null, to_c: -2, people: 220333 }, { from_c: -2, to_c: 0, people: 1405339 }, { from_c: 0, to_c: 2, people: 1193894 }, { from_c: 2, to_c: 4, people: 50901 }, { from_c: 4, to_c: null, people: 934 }],
  by_cover: [{ cover: "trees", area_share: 0.1407, relative_temperature_c: -2.44 }, { cover: "built", area_share: 0.2956, relative_temperature_c: -0.1 }],
  tree_m2_per_person: 18.4, priority_cells: 44, priority_people: 302328,
  history: { years: [2014, 2016], passes: 8, typical_land_c: 38, compared: 1725, warmer: 109, cooler: 110 },
} // prettier-ignore

const about = (name: string, source: string) => ({ name, meaning: `What ${name} means`, unit: "°C", source, resolution: "480 m cells, from 30 m pixels" })
const DATASET: Dataset = {
  asked: { months: [3, 5] },
  view: { bounds: [85.1, 25.595, 85.12, 25.605], width: 2, height: 2, picture: "view_picture.jpg", layers: [{ variable: "surface_temperature_c", file: "view_surface_temperature_c.png", scale: 100 }] },
  variables: [about("surface_temperature_c", "Landsat Collection 2 Level-2"), about("priority", "Landsat Collection 2 Level-2, High Resolution Settlement Layer"), about("change_c", "Landsat Collection 2 Level-2")],
  sources: [{ name: "Landsat Collection 2 Level-2", provider: "U.S. Geological Survey", licence: "No restrictions on use", credit: "USGS/NASA Landsat Program", doi: "https://doi.org/10.5066/P9OGBGM6", accessed: "25 December 2026" }, { name: "High Resolution Settlement Layer", provider: "Meta", licence: "CC BY 4.0", credit: "Meta and CIESIN", doi: null, accessed: "25 December 2026" }],
  assumptions: ["The values are the temperature of surfaces."],
  limits: ["Metal roofs can look cooler than they are."],
  method: { name: "City heat study", version: "1", formulas: ["NDVI = (NIR - red) / (NIR + red)"] },
} // prettier-ignore

const study = (changes: Partial<Schemas["HeatMapOut"]> = {}): Schemas["HeatMapOut"] => ({
  id: JOB, project_id: PROJECT, name: "Patna", engine: "city", status: "completed", progress: 1, engine_name: "City heat study", engine_version: "1", validation: "unvalidated",
  settings: { name: "Patna", box: [85.02, 25.54, 85.28, 25.68], months: [3, 5], years: [2024, 2026], earlier_years: [2014, 2016], cell_m: 480 },
  assumptions: [], warnings: [], summary: SUMMARY as unknown as Record<string, never>, error: null, retry_of: null, asked_by: "Asha",
  created_at: "2026-12-25T10:00:00Z", started_at: "2026-12-25T10:00:01Z", finished_at: "2026-12-25T10:01:14Z",
  outputs: ["dataset.json", "cells.geojson", "cells.csv", "layers_30m.tif", "README.txt", "view_ndvi.png"].map((name) => ({ name, size_bytes: 2048, sha256: "" })),
  ...changes,
}) // prettier-ignore

const replies = (items: Schemas["HeatMapOut"][], permissions?: Schemas["Action"][], working = true) => ({
  "GET /auth/me": { body: me() },
  [`GET /projects/${PROJECT}`]: { body: project(permissions) },
  [`GET /projects/${PROJECT}/site`]: { body: null as unknown },
  [`GET /projects/${PROJECT}/devices`]: { body: NOTHING as unknown },
  [`GET ${maps}`]: { body: { items, total: items.length, working } },
  [`GET ${maps}/${JOB}/outputs/dataset.json`]: { body: DATASET },
  [`GET ${maps}/${JOB}/outputs/cells.geojson`]: { body: CELLS },
})

beforeEach(() => vi.useRealTimers())

test("an area is a box around a place, never larger than a study may be", () => {
  const box = boxAround([85.15, 25.61], 26, 15)
  const size = sizeOf(box)
  expect(size.center[0]).toBeCloseTo(85.15, 4)
  expect(size.width_km).toBeCloseTo(26, 1)
  expect(size.height_km).toBeCloseTo(15, 1)
  const [w, s, e, n] = boxAround([10.123456, 59.9], 40, 40)
  expect((e - w) * 111.32 * Math.cos((((s + n) / 2) * Math.PI) / 180)).toBeLessThanOrEqual(40)
  expect((n - s) * 111.32).toBeLessThanOrEqual(40)
})

test("the usual years are the last three whose months are over, and three from ten years before", () => {
  expect(usualYears(new Date("2026-12-25"), [3, 5])).toEqual({ years: [2024, 2026], earlier: [2014, 2016] })
  expect(usualYears(new Date("2026-04-25"), [3, 5])).toEqual({ years: [2023, 2025], earlier: [2013, 2015] })
  expect(usualYears(new Date("2026-12-25"), [11, 1])).toEqual({ years: [2023, 2025], earlier: [2013, 2015] }) // ends in the year after
  expect(usualYears(new Date("2025-01-10"), [3, 5])).toEqual({ years: [2022, 2024], earlier: [2013, 2014] }) // no satellite before 2013
})

test("a point finds its cell and its pixel, and nothing outside the study", () => {
  expect(cellAt(CELLS, [85.1088, 25.6035], 480)?.properties.id).toBe("A1")
  expect(cellAt(CELLS, [85.111, 25.6005], 480)?.properties.id).toBe("B1")
  expect(cellAt(CELLS, [85.13, 25.602], 480)).toBeNull()
  const view = { bounds: [85, 25, 85.4, 25.4] as [number, number, number, number], width: 4, height: 4 }
  expect(pixelAt(view, [85.05, 25.39])).toBe(0)
  expect(pixelAt(view, [85.39, 25.01])).toBe(15)
  expect(pixelAt(view, [84.9, 25.2])).toBe(-1)
  expect(pixelAt({ ...view, bounds: [0, 0, 60, 60], height: 100 }, [1, 30])).toBe(58 * 4) // rows are even on the map, not in degrees
})

test("a change that isn't clear has no colour of its own", () => {
  const [unclear, clear, water] = CELLS.features.map((f) => cellColor("change_c", f.properties, SUMMARY))
  expect(unclear).not.toBe(clear)
  expect(cellColor("change_c", { ...CELLS.features[0]!.properties, change_c: 3.9 }, SUMMARY)).toBe(unclear)
  expect(water).toBeNull() // nothing is known
  expect(cellColor("priority", CELLS.features[2]!.properties, SUMMARY)).toBeNull()
  const heat = scaleOf("surface_temperature_c", SUMMARY)
  expect(colorOf("surface_temperature_c", NaN, heat)).toBeNull()
  expect(colorOf("surface_temperature_c", 41, heat)).not.toBeNull()
})

test("the colours cover what most of the land is, in round steps", () => {
  expect(scaleOf("surface_temperature_c", SUMMARY)!.stops).toEqual([36, 38.5, 41, 43.5, 46]) // 35.8 to 45.6 °C
  expect(scaleOf("priority", SUMMARY)).toBeNull()
})

test("months and years read as people say them", () => {
  expect(monthsAndYears([3, 5], [2024, 2026])).toBe("March to May, 2024 to 2026")
  expect(monthsAndYears([4, 4], [2025, 2025])).toBe("April 2025")
})

test("the map says what it shows, its unit, when, how finely, and whose data it is", async () => {
  const { user } = start(page, replies([study()]))
  expect(await screen.findByTestId("city-map")).toBeVisible()
  const legend = await screen.findByRole("figure", { name: "Surface temperature" })
  expect(legend).toHaveTextContent("°C")
  expect(legend).toHaveTextContent("March to May, 2024 to 2026")
  expect(legend).toHaveTextContent("8 clear mornings at about 10:18")
  expect(legend).toHaveTextContent("30 m pixels")
  expect(legend).toHaveTextContent("USGS/NASA Landsat Program")
  expect(legend).toHaveTextContent(/not the air/i)
  await user.click(screen.getByRole("button", { name: "point at it" }))
  expect(within(legend).getByRole("status")).toHaveTextContent("41.3 °C") // of the pixel, not of the cell
})

test("a cell shows its own numbers, and why it stands out", async () => {
  const { user } = start(page, replies([study()]))
  await user.click(await screen.findByRole("button", { name: "pick a point" }))
  const about = await screen.findByRole("region", { name: "Cell A1" })
  expect(about).toHaveTextContent("0.7 °C hotter than typical land")
  expect(about).toHaveTextContent("7,606")
  expect(about).toHaveTextContent("99%")
  expect(about).toHaveTextContent("among the hottest quarter, the most populated quarter and the least green quarter")
  expect(about).toHaveTextContent("No clear change") // −0.1 ± 0.3 says nothing
})

test("other layers show cells, and a clear change counts apart from the rest", async () => {
  const { user } = start(page, replies([study()]))
  await user.selectOptions(await screen.findByLabelText("Show"), "Change since 2014–2016")
  const legend = await screen.findByRole("figure", { name: "Change since 2014–2016" })
  expect(legend).toHaveTextContent("No clear change")
  expect(legend).toHaveTextContent("8 clear mornings at about 10:18, against 8 in 2014 to 2016")
  await waitFor(() => expect(screen.getByTestId("city-map")).toHaveAttribute("data-cells", "2")) // one is unknown
  const history = screen.getByRole("region", { name: "What changed" })
  expect(history).toHaveTextContent("109 cells became clearly hotter")
  expect(history).toHaveTextContent("1,506 of 1,725 show no clear change")
  expect(history).toHaveTextContent(/not a trend/)
})

test("data that isn't from the study's own mornings says when it is from", async () => {
  const { user } = start(page, replies([study()]))
  await user.selectOptions(await screen.findByLabelText("Show"), "People")
  const legend = await screen.findByRole("figure", { name: "People" })
  expect(legend).toHaveTextContent("Published in 2022")
  expect(legend).not.toHaveTextContent("mornings")
  await user.selectOptions(screen.getByLabelText("Show"), "Land cover")
  const cover = await screen.findByRole("figure", { name: "Land cover" })
  expect(cover).toHaveTextContent("2021")
  expect(cover).not.toHaveTextContent("mornings")
})

test("the first places to look at can be opened, and people are counted by heat", async () => {
  const { user } = start(page, replies([study()]))
  const first = await screen.findByRole("region", { name: "Where to look first" })
  expect(first).toHaveTextContent("44 cells with 302,328 people")
  await user.click(within(first).getByRole("button", { name: "A1" }))
  expect(await screen.findByRole("region", { name: "Cell A1" })).toBeVisible()
  const people = screen.getByRole("table", { name: /People by surface heat/ })
  expect(within(people).getByRole("row", { name: /More than 4 °C hotter/ })).toHaveTextContent("934")
  expect(within(people).getByRole("row", { name: /No clear view/ })).toHaveTextContent("2,569")
  expect(within(screen.getByRole("table", { name: /covered with/ })).getByRole("row", { name: /Trees/ })).toHaveTextContent("2.4 °C cooler")
})

test("the plot and the stations are placed in the study, with air and surface apart", async () => {
  const plot = { type: "Polygon", coordinates: [[[85.1065, 25.6015], [85.1075, 25.6015], [85.1075, 25.6025], [85.1065, 25.6015]]] }
  const site = { revision: 1, boundary: plot, measurements: { center: [85.107, 25.602] } }
  const device = { id: "d1", name: "Rooftop", placement: "outdoors", state: "online", longitude: 85.1118, latitude: 25.602, latest: [{ variable: "air_temperature", unit: "°C", value: 31.2, at: "2026-12-25T10:00:00Z" }] }
  start(page, {
    ...replies([study()]),
    [`GET /projects/${PROJECT}/site`]: { body: site },
    [`GET /projects/${PROJECT}/devices`]: { body: { items: [device, { ...device, id: "d2", name: "Hall", placement: "indoors" }, { ...device, id: "d3", name: "Elsewhere", longitude: 77 }], total: 3 } },
  })
  expect(await screen.findByRole("region", { name: "Cell A1" })).toHaveTextContent("Your plot is in this cell")
  const stations = await screen.findByRole("table", { name: /Stations in this area/ })
  const row = within(stations).getByRole("row", { name: /Rooftop/ })
  expect(row).toHaveTextContent("31.2 °C")
  expect(row).toHaveTextContent("3.2 °C cooler")
  expect(within(stations).queryByText("Hall")).toBeNull()
  expect(within(stations).queryByText("Elsewhere")).toBeNull()
  expect(screen.getByText(/can't be compared directly/)).toBeVisible()
})

test("the files, sources and limits come with the study", async () => {
  start(page, replies([study({ warnings: ["Only 3 passes were clear."] })]))
  expect(await screen.findByText("Only 3 passes were clear.")).toBeVisible()
  expect(await screen.findByRole("link", { name: /Every cell as a table/ })).toHaveAttribute("href", `/api/v1${maps}/${JOB}/outputs/cells.csv`)
  expect(screen.queryByText(/view_ndvi/)).toBeNull()
  expect(screen.getByText("Metal roofs can look cooler than they are.")).toBeInTheDocument()
  expect(screen.getByText(/No restrictions on use/)).toBeInTheDocument()
  expect(screen.getByText(/CC BY 4.0/)).toBeInTheDocument() // this one has no DOI
  expect(screen.getAllByText(/Not checked against/).length).toBeGreaterThan(0)
})

test("a new study asks for the area, months and years, and then shows its progress", async () => {
  let items: Schemas["HeatMapOut"][] = []
  const { calls, user } = start(page, {
    ...replies([]),
    [`GET ${maps}`]: () => ({ body: { items, total: items.length, working: true } }),
    "GET /geo/search": { body: { items: [{ name: "Gaya", detail: "Bihar, India", longitude: 85, latitude: 24.79, box: [84.95, 24.74, 85.05, 24.84] }] } },
    [`POST ${maps}`]: () => {
      items = [study({ name: "Gaya", status: "running", progress: 0.4, summary: {}, outputs: [] })]
      return { status: 201, body: items[0] }
    },
    [`POST ${maps}/${JOB}/cancel`]: () => {
      items = [study({ name: "Gaya", status: "cancelled", summary: {}, outputs: [] })]
      return { body: items[0] }
    },
  })
  await user.click(await screen.findByRole("button", { name: "New study" }))
  expect(screen.getByLabelText("Name")).toHaveValue("Patna") // the pilot
  await user.type(screen.getByLabelText("Find a place or coordinates"), "gaya{Enter}")
  await user.click(await screen.findByRole("button", { name: /Gaya/ }))
  expect(screen.getByLabelText("Name")).toHaveValue("Gaya")
  expect(screen.getByLabelText("West to east (km)")).toHaveValue("10.1")
  expect(screen.getByLabelText("South to north (km)")).toHaveValue("11.1")
  await user.click(screen.getByRole("button", { name: "Start the study" }))
  const sent = await waitFor(() => calls.find((c) => c.key === `POST ${maps}`)!.body as Schemas["HeatMapIn"])
  expect(sent).toMatchObject({ name: "Gaya", months: [3, 5], cell_m: 480 })
  expect(sent.years[1] - sent.years[0]).toBe(2)
  expect(sent.earlier_years![1]).toBeLessThan(sent.years[0])
  expect(sent.box[0]).toBeCloseTo(84.95, 3)
  expect(sent.box[3]).toBeCloseTo(24.84, 3)
  expect(await screen.findByRole("progressbar")).toHaveAttribute("value", "0.4")
  await user.click(screen.getByRole("button", { name: "Cancel study" }))
  expect(await screen.findByText(/was cancelled/)).toBeVisible()
  expect(screen.getByRole("button", { name: "Run again" })).toBeVisible()
})

test("a failed study says why and can be repeated by those who may", async () => {
  const failed = study({ status: "failed", error: "Only 1 clear pass was found.", summary: {}, outputs: [] })
  start(page, replies([failed]))
  expect(await screen.findByText("Only 1 clear pass was found.")).toBeVisible()
  expect(screen.getByRole("button", { name: "Run again" })).toBeVisible()
})

test("a viewer can look but not start or repeat anything", async () => {
  start(page, replies([study({ status: "failed", error: "It broke.", summary: {}, outputs: [] })], ["view"]))
  expect(await screen.findByText("It broke.")).toBeVisible()
  expect(screen.queryByRole("button", { name: "Run again" })).toBeNull()
  expect(screen.queryByRole("button", { name: "New study" })).toBeNull()
})

test("a waiting study says when nothing is there to run it", async () => {
  start(page, replies([study({ status: "queued", progress: 0, summary: {}, outputs: [] })], undefined, false))
  expect(await screen.findByText(/worker isn't running/)).toBeVisible()
})
