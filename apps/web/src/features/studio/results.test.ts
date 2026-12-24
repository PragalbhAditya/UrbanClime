import { expect, test } from "vitest"
import { along, colorAt, LIGHT_RAMP, paint, scaleFor, SUN_RAMP, valueAt, VARIABLES, type Grid } from "./results"

const GRID: Grid = {
  id: "ground", kind: "ground", object_id: null, name: "Ground", origin: [0, 0, 0], u: [1, 0, 0], v: [0, 1, 0],
  cell_u: 1, cell_v: 1, nu: 2, nv: 2, values: [[0, 5, null, 10], [1, 1, null, 1]],
}

test("a cell is found from where the pointer is on the surface", () => {
  expect(valueAt(GRID, 0, 0.25, 0.25)).toBe(0)
  expect(valueAt(GRID, 0, 0.75, 0.25)).toBe(5)
  expect(valueAt(GRID, 0, 0.25, 0.75)).toBeNull()
  expect(valueAt(GRID, 0, 1, 1)).toBe(10) // the very edge
  expect(valueAt(GRID, 1, 0.75, 0.75)).toBe(1)
})

test("cells that don't exist are left clear, never painted as zero", () => {
  const pixels = paint(GRID, 0, { ramp: SUN_RAMP, stops: [0, 5, 10], over: false })
  expect([3, 7, 11, 15].map((i) => pixels[i])).toEqual([255, 255, 0, 255])
  expect([...pixels.slice(0, 3)]).toEqual(colorAt(SUN_RAMP, 0))
  expect([...pixels.slice(12, 15)]).toEqual(colorAt(SUN_RAMP, 1))
})

test("every date shares one scale, so seasons can be compared", () => {
  expect(scaleFor("direct_sun_hours", [GRID]).stops).toEqual([0, 5, 10])
  expect(scaleFor("direct_sun_hours", [{ ...GRID, values: [[0.2, null, null, 0.4]] }]).stops).toEqual([0, 0.5, 1])
})

test("the limits that matter for daylight are spread along the scale, and brighter spots are owned up to", () => {
  const scale = scaleFor("daylight_illuminance", [{ ...GRID, values: [[0, 300, 650, 40_000]] }])
  expect(scale).toMatchObject({ stops: [0, 100, 300, 1000, 3000], over: true })
  expect([0, 50, 300, 650, 3000, 40_000].map((v) => along(scale.stops, v))).toEqual([0, 0.125, 0.5, 0.625, 1, 1])
})

test("more is always lighter", () => {
  for (const ramp of [SUN_RAMP, LIGHT_RAMP]) {
    const light = (t: number) => colorAt(ramp, t).reduce((a, b) => a + b)
    for (let i = 1; i <= 20; i++) expect(light(i / 20)).toBeGreaterThan(light((i - 1) / 20))
  }
})

test("amber is kept for the sun", () => {
  const amber = Object.entries(VARIABLES).filter(([, v]) => v.ramp === SUN_RAMP)
  expect(amber.map(([name]) => name)).toEqual(["direct_sun_hours", "sunlight_hours", "solar_gain", "global_radiation"])
})
