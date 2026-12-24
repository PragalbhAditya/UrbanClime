import { screen, waitFor, within } from "@testing-library/react"
import { beforeEach, expect, test, vi } from "vitest"
import type { Polygon } from "@/lib/geojson"
import type { Schemas } from "@/services/api"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"

const PLOT: Polygon = { type: "Polygon", coordinates: [[[85.143, 25.617], [85.144, 25.617], [85.144, 25.618], [85.143, 25.617]]] }

// jsdom has no WebGL. This stands in for the map; the real one is tested in e2e/site-map.spec.ts.
vi.mock("./site-map", () => ({
  default: (props: { tool: { type: string }; onPlot: (p: Polygon) => void; onShape: (g: unknown) => void; plot: Polygon | null }) => (
    <div data-testid="map" data-tool={props.tool.type} data-plot={JSON.stringify(props.plot)}>
      <button onClick={() => props.onPlot(PLOT)}>finish outline</button>
      <button onClick={() => props.onShape({ type: "Point", coordinates: [85.1435, 25.6175] })}>finish shape</button>
    </div>
  ),
}))

const SIZES: Schemas["Measurements"] = {
  area_m2: 8093.7128448,
  perimeter_m: 400,
  center: [85.1435, 25.6175],
  sides: [{ length_m: 100, bearing_deg: 90 }, { length_m: 110, bearing_deg: 0 }, { length_m: 190, bearing_deg: 222 }],
  utm_epsg: 32645,
}
const SITE: Schemas["SiteOut"] = {
  revision: 3, boundary: PLOT, origin: "drawn", crs: "EPSG:4326", saved_by: "Asha", created_at: "2026-12-24T10:00:00Z", measurements: SIZES,
}
const BUILDING: Schemas["FeatureOut"] = {
  id: "0199a000-0000-7000-8000-0000000000b1", kind: "building", name: "", geometry: PLOT, height_m: null, height_source: null,
  width_m: null, elevation_m: null, properties: {}, origin: "openstreetmap", external_id: "way/1", source: "OpenStreetMap contributors",
  licence: "ODbL 1.0", crs: "EPSG:4326", acquired_at: "2026-12-24T10:00:00Z", data_date: null, resolution_m: null, edited_at: null,
}
const BASE = `/projects/${PROJECT}`

function open(replies: Parameters<typeof start>[1] = {}, permissions?: Schemas["Action"][]) {
  return start(`/o/${ORG}/projects/${PROJECT}/map`, {
    "GET /auth/me": { body: me() },
    [`GET ${BASE}`]: { body: project(permissions) },
    [`GET ${BASE}/site`]: { body: null },
    [`GET ${BASE}/site/features`]: { body: NOTHING },
    "GET /geo/config": { body: { imagery_tiles_url: null, imagery_attribution: "" } },
    "POST /geo/measure": { body: SIZES },
    ...replies,
  })
}

beforeEach(() => localStorage.clear())

test("a drawn plot is measured, then saved from the version it started from", async () => {
  const { calls, user } = open({
    [`GET ${BASE}/site`]: { body: SITE },
    [`PUT ${BASE}/site`]: { body: { ...SITE, revision: 4 } },
  })
  await user.click(await screen.findByRole("button", { name: "Draw again" }))
  expect(await screen.findByTestId("map")).toHaveAttribute("data-tool", "draw")
  await user.click(screen.getByRole("button", { name: "finish outline" }))
  expect(await screen.findByText("8,094 m²")).toBeVisible()
  await user.click(screen.getByRole("button", { name: "Save plot" }))
  await waitFor(() => expect(screen.getByTestId("map")).toHaveAttribute("data-tool", "none"))
  const sent = calls.find((c) => c.key === `PUT ${BASE}/site`)
  expect(sent?.body).toEqual({ boundary: PLOT, origin: "drawn", base_revision: 3 })
})

test("when someone else saved first, the outline isn't lost", async () => {
  const { user } = open({ [`PUT ${BASE}/site`]: { status: 409, body: { detail: "Someone else saved this plot." } } })
  await user.click(await screen.findByRole("button", { name: "Draw plot" }))
  await user.click(await screen.findByRole("button", { name: "finish outline" }))
  await user.click(await screen.findByRole("button", { name: "Save plot" }))
  expect(await screen.findByText("Someone else saved this plot.")).toBeVisible()
  expect(screen.getByTestId("map")).toHaveAttribute("data-plot", JSON.stringify(PLOT))
})

test("an outline the server refuses can't be saved", async () => {
  const { user } = open({ "POST /geo/measure": { status: 422, body: { detail: "The outline crosses itself." } } })
  await user.click(await screen.findByRole("button", { name: "Draw plot" }))
  await user.click(await screen.findByRole("button", { name: "finish outline" }))
  expect(await screen.findByText("The outline crosses itself.")).toBeVisible()
  expect(screen.getByRole("button", { name: "Save plot" })).toBeDisabled()
})

test("dimensions become a plot at the middle of the map", async () => {
  const { calls, user } = open({ "POST /geo/rectangle": { body: { boundary: PLOT, measurements: SIZES } } })
  await user.click(await screen.findByRole("button", { name: "Enter dimensions" }))
  await user.type(screen.getByLabelText("Width (m)"), "40")
  await user.type(screen.getByLabelText("Depth (m)"), "25.5")
  await user.click(screen.getByRole("button", { name: "Place plot" }))
  expect(await screen.findByRole("button", { name: "Save plot" })).toBeEnabled()
  expect(calls.find((c) => c.key === "POST /geo/rectangle")?.body).toEqual({
    longitude: 85.1376, latitude: 25.5941, width_m: 40, depth_m: 25.5, bearing_deg: 0,
  })
})

test("a file with several shapes asks which one is the plot", async () => {
  const { user } = open()
  const feature = (name: string) => ({ type: "Feature", properties: { name }, geometry: PLOT })
  const text = JSON.stringify({ type: "FeatureCollection", features: [feature("North field"), feature("South field")] })
  await screen.findByRole("button", { name: "Import GeoJSON" })
  await user.upload(screen.getByTestId("plot-file"), new File([text], "land.geojson"))
  await user.click(await screen.findByRole("button", { name: "South field" }))
  expect(await screen.findByRole("button", { name: "Save plot" })).toBeEnabled()
})

test("the unit is remembered", async () => {
  const { user } = open({ [`GET ${BASE}/site`]: { body: SITE } })
  expect(await screen.findByText("8,094 m²")).toBeVisible()
  await user.selectOptions(screen.getByLabelText("Units"), "Acres")
  expect(screen.getByText("2 acres")).toBeVisible()
  expect(screen.getByText("1,312 ft")).toBeVisible()
  expect(localStorage.getItem("area-unit")).toBe("acre")
})

test("people who can only view get no editing tools", async () => {
  open({ [`GET ${BASE}/site`]: { body: SITE }, [`GET ${BASE}/site/features`]: { body: { items: [BUILDING], total: 1 } } }, ["view"])
  expect(await screen.findByText("1 of 1 buildings have no known height.", { exact: false })).toBeVisible()
  for (const name of ["Draw again", "Edit corners", "Import GeoJSON", "Bring in", "Place on map", "Add the next height"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  }
})

test("missing building heights are pointed out and can be filled in one after another", async () => {
  const url = `${BASE}/site/features/${BUILDING.id}`
  const { calls, user } = open({
    [`GET ${BASE}/site`]: { body: SITE },
    [`GET ${BASE}/site/features`]: { body: { items: [BUILDING], total: 1 } },
    [`PATCH ${url}`]: { body: { ...BUILDING, height_m: 12 } },
  })
  await user.click(await screen.findByRole("button", { name: "Add the next height" }))
  const form = screen.getByRole("region", { name: "Building" })
  expect(within(form).getByText("ODbL 1.0")).toBeVisible()
  await user.type(within(form).getByLabelText("Height (m)"), "12")
  await user.click(within(form).getByRole("button", { name: "Save changes" }))
  await waitFor(() => expect(calls.find((c) => c.key === `PATCH ${url}`)?.body).toEqual({ name: "", height_m: 12 }))
})

test("something placed by hand is sent with its kind", async () => {
  const tree = { ...BUILDING, id: "0199a000-0000-7000-8000-0000000000b2", kind: "tree" as const, origin: "user" as const }
  const { calls, user } = open({ [`GET ${BASE}/site`]: { body: SITE }, [`POST ${BASE}/site/features`]: { status: 201, body: tree } })
  await user.selectOptions(await screen.findByLabelText("Add something by hand"), "Tree")
  await user.click(screen.getByRole("button", { name: "Place on map" }))
  await user.click(screen.getByRole("button", { name: "finish shape" }))
  await waitFor(() =>
    expect(calls.find((c) => c.key === `POST ${BASE}/site/features`)?.body).toEqual({
      kind: "tree", name: "", geometry: { type: "Point", coordinates: [85.1435, 25.6175] },
    }),
  )
})
