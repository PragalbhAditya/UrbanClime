import { expect, test } from "vitest"
import { remove } from "./model"
import type { Scene } from "./plan"
import { addObject, duplicateObject, findObject, groundArea, moveObject, SITE_KINDS, startingPoints } from "./site"

const surfaces = Object.fromEntries(SITE_KINDS.map(({ kind }) => [kind, `material-${kind}`]))
const empty = (): Scene => ({ schema_version: 1, origin: { longitude: 85, latitude: 25 }, buildings: [], objects: [] })

test.each(SITE_KINDS.map((k) => k.kind))("%s starts with a size, a surface and its own name", (kind) => {
  const scene = empty()
  const first = findObject(scene, addObject(scene, kind, startingPoints(kind), surfaces))!
  addObject(scene, kind, startingPoints(kind), surfaces)
  expect(groundArea(first)).toBeGreaterThan(0)
  expect(new Set(scene.objects.map((o) => o.name)).size).toBe(2)
  if (first.shape !== "tree") expect(first.material_id).toBe(`material-${kind}`)
})

test("a bent road covers the same ground as in the Python code", () => {
  const scene = empty()
  const road = findObject(scene, addObject(scene, "road", [[0, 0], [10, 0], [10, 10]], surfaces))!
  if (road.shape === "strip") road.width_m = 2
  expect(groundArea(road)).toBeCloseTo(40 - 1 + Math.PI / 4, 9)
})

test("things are moved, copied and removed", () => {
  const scene = empty()
  const id = addObject(scene, "lawn", [[0, 0], [0, 4], [6, 4], [6, 0]], surfaces) // drawn clockwise
  const lawn = findObject(scene, id)!
  moveObject(lawn, [1, -1])
  expect(lawn.shape === "area" && lawn.points).toEqual([[7, -1], [7, 3], [1, 3], [1, -1]])
  const copy = findObject(scene, duplicateObject(scene, id))!
  expect(groundArea(copy)).toBe(24)
  expect(copy.id).not.toBe(id)
  remove(scene, id)
  expect(scene.objects.map((o) => o.id)).toEqual([copy.id])
})
