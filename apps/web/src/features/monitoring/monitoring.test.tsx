import { screen, waitFor, within } from "@testing-library/react"
import { expect, test, vi } from "vitest"
import type { Schemas } from "@/services/api"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"
import { neat } from "./stations"
import { runs, ticksFor } from "./time-chart"

vi.mock("./station-map", () => ({
  default: (props: { onPlace?: (at: [number, number]) => void }) =>
    props.onPlace ? <button type="button" onClick={() => props.onPlace!([85.15, 25.62])}>click on the map</button> : <div data-testid="map" />,
}))

type Device = Schemas["DeviceOut"]
const ROOF = "0199a000-0000-7000-8000-0000000000a1"
const JOB = "0199a000-0000-7000-8000-0000000000b1"
const page = `/o/${ORG}/projects/${PROJECT}/stations`
const devices = `/projects/${PROJECT}/devices`
const one = `${devices}/${ROOF}`

const device = (changes: Partial<Device> = {}): Device => ({
  id: ROOF, name: "Rooftop", placement: "outdoors", latitude: 25.61751, longitude: 85.14352, height_m: 2, hardware: "ESP32, SHT31",
  shielded: true, interval_s: 300, zone: "Asia/Kolkata", offsets: {}, calibrated_on: null, calibration_note: "", firmware: "1.0.0",
  created_at: "2026-12-01T00:00:00Z", last_seen_at: new Date().toISOString(), state: "online", problems: [],
  latest: [
    { variable: "air_temperature", unit: "°C", value: 31.2, at: new Date().toISOString() },
    { variable: "relative_humidity", unit: "%", value: 58, at: new Date().toISOString() },
  ],
  ...changes,
}) // prettier-ignore

const series: Schemas["SeriesOut"] = {
  variable: "air_temperature", unit: "°C", zone: "Asia/Kolkata", start: "2026-12-24T18:30:00Z", end: "2026-12-25T06:30:00Z",
  bucket_s: 300, left_out: 2,
  points: [
    { at: "2026-12-24T19:00:00Z", mean: 12, low: 11.5, high: 12.5, count: 1 },
    { at: "2026-12-24T19:05:00Z", mean: 14, low: 13.5, high: 14.5, count: 3 },
  ],
} // prettier-ignore

const replies = (found: Device[], permissions?: Schemas["Action"][]) => ({
  "GET /auth/me": { body: me() },
  [`GET /projects/${PROJECT}`]: { body: project(permissions) },
  [`GET /projects/${PROJECT}/site`]: { body: null },
  [`GET ${devices}`]: { body: { items: found, total: found.length } },
  [`GET ${one}/readings`]: { body: series },
})

test("a station's readings show with their unit, source and what was left out", async () => {
  start(page, replies([device({ problems: ["The battery is low (3.31 V)."] })]))
  expect(await screen.findByRole("heading", { name: "Rooftop" })).toBeVisible()
  const now = screen.getByLabelText("Latest readings")
  expect(within(now).getByText("31.2 °C")).toBeVisible()
  expect(within(now).getByText("58 %")).toBeVisible()
  expect(screen.getByText(/^Measured /)).toBeVisible() // a last reading may be old
  expect(screen.getByText("The battery is low (3.31 V).")).toBeVisible()
  expect(await screen.findByRole("img", { name: /Air temperature/ })).toBeVisible()
  const stats = screen.getByLabelText("In this period")
  expect(stats).toHaveTextContent("Lowest11.5 °C")
  expect(stats).toHaveTextContent("Average13.5 °C") // of readings, not of points
  expect(stats).toHaveTextContent("Highest14.5 °C")
  expect(screen.getByText(/2 impossible readings are left out/)).toBeVisible()
  expect(screen.getByText(/has not been calibrated/)).toBeVisible()
  expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute("href", expect.stringContaining(`${one}/readings.csv?start=`))
})

test("registering a station shows its key once, ready for the station", async () => {
  let listed: Device[] = []
  const { calls, user } = start(page, {
    ...replies([]),
    [`GET ${devices}`]: () => ({ body: { items: listed, total: listed.length } }),
    [`POST ${devices}`]: () => {
      listed = [device({ state: "waiting", latest: [], last_seen_at: null })]
      return { status: 201, body: { ...listed[0], key: "the-secret-key" } }
    },
  })
  await user.click(await screen.findByRole("button", { name: "Add station" }))
  await user.type(screen.getByLabelText("Name"), "Rooftop")
  await user.click(await screen.findByRole("button", { name: "click on the map" }))
  expect(screen.getByLabelText("Position")).toHaveValue("25.62000, 85.15000")
  await user.click(screen.getByLabelText(/shield/))
  await user.click(screen.getByRole("button", { name: "Register station" }))
  const shown = await screen.findByLabelText("config.json")
  expect(JSON.parse((shown as HTMLTextAreaElement).value)).toMatchObject({ key: "the-secret-key", interval_s: 300, url: `${window.location.origin}/api/v1/readings` })
  expect(calls.find((c) => c.key.startsWith("POST"))?.body).toEqual({
    name: "Rooftop", placement: "outdoors", latitude: 25.62, longitude: 85.15, height_m: 2, hardware: "", shielded: true, interval_s: 300,
  }) // prettier-ignore
  await user.click(screen.getByRole("button", { name: "Done" }))
  expect(await screen.findByText(/hasn't sent anything yet/)).toBeVisible()
  expect(screen.queryByText(/the-secret-key/)).not.toBeInTheDocument()
})

test("a position that can't be read is refused before anything is sent", async () => {
  const { calls, user } = start(page, replies([]))
  await user.click(await screen.findByRole("button", { name: "Add station" }))
  await user.type(screen.getByLabelText("Name"), "Rooftop")
  await user.type(screen.getByLabelText("Position"), "somewhere")
  await user.click(screen.getByRole("button", { name: "Register station" }))
  expect(await screen.findByRole("alert")).toHaveTextContent(/latitude, then longitude/)
  expect(calls.some((c) => c.key.startsWith("POST"))).toBe(false)
})

test("a correction is saved with its date and what it was compared with", async () => {
  const { calls, user } = start(page, { ...replies([device()]), [`PUT ${one}/calibration`]: { body: device() } })
  await user.click(await screen.findByRole("button", { name: "Calibrate" }))
  const field = screen.getByLabelText("Air temperature (°C)")
  await user.clear(field)
  await user.type(field, "-0.5")
  await user.type(screen.getByLabelText("Compared with"), "Reference thermometer")
  await user.click(screen.getByRole("button", { name: "Save correction" }))
  await waitFor(() => expect(calls.some((c) => c.key.startsWith("PUT"))).toBe(true))
  expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toMatchObject({
    offsets: { air_temperature: -0.5, relative_humidity: 0 }, note: "Reference thermometer",
  }) // prettier-ignore
})

test("an outdoor station can be compared with NASA, and the difference says which way", async () => {
  const points = [{ at: "2026-12-24T19:00:00Z", measured: 12, modelled: 10.5 }]
  const { user } = start(page, {
    ...replies([device()]),
    [`GET ${one}/comparison`]: {
      body: {
        variable: "air_temperature", unit: "°C", zone: "Asia/Kolkata", source: "NASA POWER Project's Hourly v2.10.6", credit: "", points,
        agreement: { hours: 1, bias: -1.5, mean_absolute_error: 1.5, rmse: 1.5, r2: null }, notes: ["A note."],
      },
    },
  }) // prettier-ignore
  await user.selectOptions(await screen.findByLabelText("Compare with"), "NASA's weather model")
  expect(await screen.findByText(/On average the model is 1.5 °C lower than the station/)).toBeVisible()
  expect(screen.getByText("A note.")).toBeVisible()
  expect(screen.getByText(/NASA POWER Project's Hourly v2.10.6/)).toBeVisible()
})

test("an indoor station is compared with a room of a finished study", async () => {
  const job = { id: JOB, engine: "energy", status: "completed", created_at: "2026-12-24T10:00:00Z", design_name: "Option A", design_revision: 3, summary: { rooms: [{ room_id: "bed-1", name: "Bedroom" }] } }
  const { user } = start(page, {
    ...replies([device({ placement: "indoors" })]),
    [`GET /projects/${PROJECT}/simulations`]: { body: { items: [job, { ...job, id: "x", status: "failed" }], total: 2, engines: {} } },
    [`GET ${one}/comparison`]: { status: 409, body: { detail: "Run it again with NASA's weather for the real year." } },
  })
  const choice = await screen.findByLabelText("Compare with")
  await screen.findByRole("option", { name: "Bedroom" })
  expect(within(choice).queryByText(/NASA/)).not.toBeInTheDocument()
  expect(within(choice).getAllByRole("option", { name: "Bedroom" })).toHaveLength(1)
  await user.selectOptions(choice, "Bedroom")
  expect(await screen.findByRole("alert")).toHaveTextContent("Run it again")
})

test("viewers see readings and no controls they can't use", async () => {
  start(page, replies([device()], ["view"]))
  await screen.findByRole("heading", { name: "Rooftop" })
  for (const name of [/add station/i, /calibrate/i, /edit/i, /retire/i, /new key/i]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  }
})

test("a project shows how its stations are", async () => {
  start(`/o/${ORG}/projects/${PROJECT}`, {
    ...replies([device(), device({ id: "2", name: "Yard", state: "silent" }), device({ id: "3", state: "retired" })]),
    [`GET /projects/${PROJECT}/files`]: { body: NOTHING },
    [`GET /projects/${PROJECT}/designs`]: { body: NOTHING },
    [`GET /projects/${PROJECT}/members`]: { body: NOTHING },
    [`GET /organizations/${ORG}/members`]: { body: NOTHING },
  })
  expect(await screen.findByText("1 of 2 online")).toBeVisible()
  expect(screen.getByRole("link", { name: "Open stations" })).toHaveAttribute("href", page)
})

test("a line stops where readings are missing", () => {
  const at = (minutes: number) => ({ at: minutes * 60_000, value: 1 })
  expect(runs([at(0), at(5), at(10), at(60), at(65)], 300).map((r) => r.length)).toEqual([3, 2])
  expect(runs([at(0), at(9), at(20)], 300).map((r) => r.length)).toEqual([3]) // a late reading isn't a gap
  expect(runs([], 300)).toEqual([])
})

test("numbers are no finer than the sensor, and zero has no sign", () => {
  expect([31.25, 58, -0.04, 93.55].map(neat)).toEqual(["31.3", "58", "0", "93.6"])
})

test("time is marked on the station's own clock", () => {
  const zone = "Asia/Kolkata"
  const day = ticksFor(Date.parse("2026-12-24T18:30:00Z"), Date.parse("2026-12-25T18:30:00Z"), zone)
  expect(day.map(([, text]) => text)).toEqual(["25 Dec", "06:00", "12:00", "18:00", "26 Dec"])
  const start = Date.parse("2026-12-24T19:30:00Z") // 01:00 in India
  expect(ticksFor(start, start + 86_400_000, zone).every(([at]) => at >= start)).toBe(true)
  const fortnight = ticksFor(Date.parse("2026-12-11T18:30:00Z"), Date.parse("2026-12-24T18:30:00Z"), zone)
  expect(fortnight.length).toBeGreaterThan(3)
  const month = ticksFor(Date.parse("2026-11-30T18:30:00Z"), Date.parse("2026-12-30T18:30:00Z"), zone)
  expect(month.length).toBeGreaterThan(3)
  expect(month.length).toBeLessThan(9)
  expect(month.every(([at]) => (at + 5.5 * 3_600_000) % 86_400_000 === 0)).toBe(true) // midnights in India
})
