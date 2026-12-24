import { expect, test } from "vitest"
import { colorAt, paint, topOf, valueAt, type Grid } from "./results"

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
  const pixels = paint(GRID, 0, 10)
  expect([3, 7, 11, 15].map((i) => pixels[i])).toEqual([255, 255, 0, 255])
  expect([...pixels.slice(0, 3)]).toEqual(colorAt(0))
  expect([...pixels.slice(12, 15)]).toEqual(colorAt(1))
})

test("every date shares one scale, so seasons can be compared", () => {
  expect(topOf([GRID])).toBe(10)
  expect(topOf([{ ...GRID, values: [[0.2, null, null, 0.4]] }])).toBe(1)
})

test("more sun is always lighter", () => {
  const light = (t: number) => colorAt(t).reduce((a, b) => a + b)
  for (let i = 1; i <= 20; i++) expect(light(i / 20)).toBeGreaterThan(light((i - 1) / 20))
})
