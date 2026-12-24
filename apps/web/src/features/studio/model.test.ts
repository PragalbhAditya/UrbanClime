import { beforeEach, describe, expect, test } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import * as model from "./model"
import { anticlockwise, corners, crossesItself, cut, edges, facing, holes, signedArea, snap, stretches, toBuilding, toSite, type Scene, type XY } from "./plan" // prettier-ignore
import { useStudio } from "./store"

const HOUSE = house.scene as unknown as Scene
const DEFAULTS = { wall: "w", floor: "f", roof: "r", window: "g", door: "d", partition: "p" }
const { expected } = house
const square = (x: number, y: number, w: number, d: number): XY[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]
const empty = (): Scene => ({ schema_version: 1, origin: { longitude: 85, latitude: 25 }, buildings: [], objects: [] })
const total = (scene: Scene) => scene.buildings[0]!.storeys[0]!.rooms.reduce((sum, r) => sum + signedArea(corners(r)), 0)

describe("the example house gives the same answers as the Python code", () => {
  const building = HOUSE.buildings[0]!
  const storey = building.storeys[0]!
  test("areas, volumes and directions", () => {
    for (const room of storey.rooms) {
      expect(signedArea(corners(room))).toBeCloseTo(expected.area_m2[room.id as "living-1"], 9)
      expect(signedArea(corners(room)) * storey.height_m).toBeCloseTo(expected.volume_m3[room.id as "living-1"], 9)
    }
    for (const { wall, a, b } of storey.rooms.flatMap(edges)) {
      const bearing = expected.facing_deg[wall.id as "living-south"]
      if (bearing !== undefined) expect(facing(building, a, b)).toBeCloseTo(bearing, 6)
    }
    expect(toSite(building, [5, 0])[0]).toBeCloseTo(expected.site_position_of_5_0[0]!, 6)
    expect(toBuilding(building, toSite(building, [3, 7]))).toEqual([expect.closeTo(3, 9), expect.closeTo(7, 9)])
  })
  test("which parts of a wall are outside", () => {
    for (const [wall, parts] of Object.entries(expected.beyond)) {
      expect(stretches(storey).get(wall)!.map((s) => [s.start, s.end, s.wallId])).toEqual(parts)
    }
  })
  test("a door cuts the wall of both rooms it joins", () => {
    const cuts = holes(storey)
    expect(cuts.get("living-east")).toMatchObject([{ left: 1.5, right: 2.4, own: true }])
    const [other] = cuts.get("bedroom-west")!
    expect(other).toMatchObject({ own: false, low: 0, high: 2.1 })
    expect([other!.left, other!.right]).toEqual([expect.closeTo(0.6, 9), expect.closeTo(1.5, 9)])
  })
})

describe("drawing", () => {
  test("a footprint becomes a building with its real size, whichever way it was drawn", () => {
    const scene = empty()
    model.addBuilding(scene, square(20, 10, 12, 8).reverse(), DEFAULTS)
    const building = scene.buildings[0]!
    expect(total(scene)).toBeCloseTo(96, 6)
    expect(corners(building.storeys[0]!.rooms[0]!).map((p) => toSite(building, p))).toContainEqual([20, 10])
  })
  test("a wall divides a room, shares out its windows and keeps the total area", () => {
    const scene = structuredClone(HOUSE)
    const storey = scene.buildings[0]!.storeys[0]!
    model.partition(scene, storey.id, [3.5, 0.5], [3.5, 3], DEFAULTS)
    expect(storey.rooms).toHaveLength(3)
    expect(total(scene)).toBeCloseTo(32, 6)
    expect(storey.rooms.map((r) => signedArea(corners(r)))).toEqual([expect.closeTo(14), expect.closeTo(12), expect.closeTo(6)])
    expect(storey.rooms.flatMap((r) => r.walls.flatMap((w) => w.openings.map((o) => o.id))).sort()).toEqual(["door-0001", "window-1"])
    const ids = storey.rooms.flatMap((r) => [r.id, ...r.walls.map((w) => w.id)])
    expect(new Set(ids).size).toBe(ids.length)
    const divider = storey.rooms[0]!.walls.find((w) => w.construction_id === "p")!
    expect(stretches(storey).get(divider.id)).toMatchObject([{ roomId: storey.rooms[2]!.id }])
  })
  test("a wall from corner to corner, and across an L-shaped room", () => {
    const scene = empty()
    model.addBuilding(scene, [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]], DEFAULTS)
    const storey = scene.buildings[0]!.storeys[0]!
    const inner = corners(storey.rooms[0]!)
    const at = (x: number, y: number): XY => [inner[0]![0] + x, inner[0]![1] + y]
    model.partition(scene, storey.id, at(0.2, 2), at(1.9, 2), DEFAULTS)
    expect(storey.rooms.map((r) => signedArea(corners(r))).sort()).toEqual([expect.closeTo(12), expect.closeTo(8)])
    const box = empty()
    model.addBuilding(box, square(0, 0, 4, 4), DEFAULTS)
    model.partition(box, box.buildings[0]!.storeys[0]!.id, [-1.9, -1.9], [1.9, 1.9], DEFAULTS)
    expect(box.buildings[0]!.storeys[0]!.rooms.map((r) => r.walls.length)).toEqual([3, 3])
  })
  test("a wall can't cut through a window or miss the room", () => {
    const scene = structuredClone(HOUSE)
    const { id } = scene.buildings[0]!.storeys[0]!
    expect(() => model.partition(scene, id, [2, 1], [2, 3], DEFAULTS)).toThrow("in the way")
    expect(() => model.partition(scene, id, [50, 1], [50, 3], DEFAULTS)).toThrow("across a room")
    expect(cut(square(0, 0, 4, 4), [9, 9], [10, 10])).toBeNull()
  })
  test("points snap to corners first, then walls, then the grid", () => {
    const to = { points: [[5, 0]] as XY[], lines: [[[5, 0], [5, 4]]] as [XY, XY][], reach: 0.3, step: 0.5 }
    expect(snap([5.2, 0.1], to)).toEqual([5, 0])
    expect(snap([5.2, 2.1], to)).toEqual([5, 2])
    expect(snap([7.2, 2.1], to)).toEqual([7, 2])
    expect(snap([7.23, 2.1], { ...to, from: [7.13, 9] })).toEqual([7.13, 2])
  })
  test("outlines that cross themselves are noticed", () => {
    expect(crossesItself([[0, 0], [4, 0], [0, 4], [4, 4]])).toBe(true)
    expect(crossesItself(anticlockwise(square(0, 0, 4, 4)))).toBe(false)
  })
})

describe("changing", () => {
  test("moving a shared corner moves it in both rooms", () => {
    const scene = structuredClone(HOUSE)
    model.moveCorner(scene, "living-east", [5.5, 0])
    const [living, bedroom] = scene.buildings[0]!.storeys[0]!.rooms
    expect(living!.walls[1]!.start).toEqual([5.5, 0])
    expect(bedroom!.walls[0]!.start).toEqual([5.5, 0])
  })
  test("a rectangular room can be given an exact size", () => {
    const scene = structuredClone(HOUSE)
    model.resizeRoom(scene, "bedroom-1", 4.25, 3)
    expect(model.rectangle(scene.buildings[0]!.storeys[0]!.rooms[1]!)).toEqual({ length: 4.25, width: 3 })
  })
  test("turning a building keeps its middle where it is", () => {
    const scene = structuredClone(HOUSE)
    const building = scene.buildings[0]!
    const before = toSite(building, [4.5, 2])
    model.rotateBuilding(scene, building.id, 200)
    expect(building.rotation_deg).toBe(-160)
    const after = toSite(building, [4.5, 2])
    expect(after).toEqual([expect.closeTo(before[0], 3), expect.closeTo(before[1], 3)])
  })
  test("scaling changes the area by the square and keeps window sizes", () => {
    const scene = structuredClone(HOUSE)
    model.scaleBuilding(scene, "building-1", 1.5)
    expect(total(scene)).toBeCloseTo(32 * 2.25, 3)
    expect(model.find(scene, "window-1")!.opening).toMatchObject({ width_m: 2, offset_m: 2 })
  })
  test("storeys stack up and down, with new IDs and no doors into the air", () => {
    const scene = structuredClone(HOUSE)
    const building = scene.buildings[0]!
    const south = building.storeys[0]!.rooms[0]!.walls[0]!
    south.openings.push({ ...south.openings[0]!, id: "front-door", kind: "door", offset_m: 3.5, width_m: 1, sill_m: 0 })
    model.addStorey(scene, building.id, "above")
    model.addStorey(scene, building.id, "below")
    expect(building.storeys.map((s) => [s.level, s.name])).toEqual([[-1, "Basement 1"], [0, "Ground floor"], [1, "Floor 1"]])
    const heights = model.elevations(building)
    expect(building.storeys.map((s) => heights.get(s.id))).toEqual([expect.closeTo(-2.55), 0.45, 3.45])
    const kinds = building.storeys.map((s) => s.rooms[0]!.walls[0]!.openings.map((o) => o.kind))
    expect(kinds).toEqual([[], ["window", "door"], ["window"]])
    const ids = JSON.stringify(scene).match(/"id":"[^"]+"/g)!
    expect(new Set(ids).size).toBe(ids.length)
    model.remove(scene, building.storeys[1]!.id)
    expect(building.storeys.map((s) => s.level)).toEqual([-1, 0])
  })
})

describe("undo", () => {
  beforeEach(() => useStudio.getState().open(HOUSE, 1))
  const name = () => useStudio.getState().scene.buildings[0]!.name
  test("steps back and forward, and a drag is one step", () => {
    const { change, undo, redo } = useStudio.getState()
    change((s) => void (s.buildings[0]!.name = "A"))
    for (const x of [1, 2, 3]) change((s) => void (s.buildings[0]!.position = [x, 0]), "drag-1")
    undo()
    expect(useStudio.getState().scene.buildings[0]!.position).toEqual([10, 20])
    expect(name()).toBe("A")
    undo()
    expect(name()).toBe("House")
    redo()
    redo()
    expect(useStudio.getState().scene.buildings[0]!.position).toEqual([3, 0])
    undo()
    change((s) => void (s.buildings[0]!.name = "B"))
    expect(useStudio.getState().future).toEqual([])
  })
  test("a change that fails leaves everything as it was", () => {
    expect(() => useStudio.getState().change((s) => model.remove(s, "living-south"))).toThrow("all its walls")
    expect(useStudio.getState().scene).toBe(HOUSE)
    expect(useStudio.getState().past).toEqual([])
  })
})
