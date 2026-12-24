/** Changes to a design. Each function edits a draft that the store then freezes into a new version. */
import type { Schemas } from "@/services/api"
import {
  anticlockwise,
  corners,
  cut,
  distance,
  edges,
  middle,
  minus,
  near,
  plus,
  rounded,
  signedArea,
  toBuilding,
  toSite,
  type Building,
  type Opening,
  type Room,
  type Scene,
  type Storey,
  type Wall,
  type XY,
} from "./plan"

export type Defaults = Schemas["LibraryOut"]["defaults"]
export type Place = { building: Building; storey?: Storey; room?: Room; wall?: Wall; opening?: Opening }

const id = () => crypto.randomUUID()

/** A mistake the person can fix. Its message is shown as it is. */
export class CantDo extends Error {}

export function find(scene: Scene, wanted: string | undefined): Place | null {
  if (!wanted) return null
  for (const building of scene.buildings) {
    if (building.id === wanted) return { building }
    for (const storey of building.storeys) {
      if (storey.id === wanted) return { building, storey }
      for (const room of storey.rooms) {
        if (room.id === wanted) return { building, storey, room }
        for (const wall of room.walls) {
          if (wall.id === wanted) return { building, storey, room, wall }
          const opening = wall.openings.find((o) => o.id === wanted)
          if (opening) return { building, storey, room, wall, opening }
        }
      }
    }
  }
  return null
}

export const depthOf = (place: Place) => place.opening ?? place.wall ?? place.room ?? place.storey ?? place.building

function must(scene: Scene, wanted: string): Place {
  const place = find(scene, wanted)
  if (!place) throw new CantDo("That part isn't in the design any more.")
  return place
}

export function newRoom(points: XY[], name: string, defaults: Defaults): Room {
  const outline = anticlockwise(points).map(rounded)
  if (outline.length < 3 || signedArea(outline) < 0.5) throw new CantDo("A room needs at least half a square metre.")
  return {
    id: id(),
    name,
    use: "other",
    walls: outline.map((start) => ({ id: id(), start, construction_id: defaults.wall!, openings: [] })),
    floor_construction_id: defaults.floor!,
    roof_construction_id: defaults.roof!,
    people: 0,
    lighting_w_m2: 0,
    equipment_w_m2: 0,
    air_changes_per_hour: 0.5,
    hvac: { heating_setpoint_c: null, cooling_setpoint_c: null },
  }
}

export function storeyName(level: number): string {
  if (level === 0) return "Ground floor"
  return level < 0 ? `Basement ${-level}` : `Floor ${level}`
}

function nextName(taken: string[], stem: string): string {
  let n = 1
  while (taken.includes(`${stem} ${n}`)) n++
  return `${stem} ${n}`
}

/** A footprint drawn on the site becomes a building with one storey that is one open room. */
export function addBuilding(scene: Scene, points: XY[], defaults: Defaults): string {
  const at = rounded(middle(points))
  const building: Building = {
    id: id(),
    name: nextName(scene.buildings.map((b) => b.name), "Building"),
    position: at,
    rotation_deg: 0,
    base_m: 0,
    storeys: [{ id: id(), name: storeyName(0), level: 0, height_m: 3, rooms: [] }],
  }
  building.storeys[0]!.rooms.push(newRoom(points.map((p) => minus(p, at)), "Room 1", defaults))
  scene.buildings.push(building)
  return building.id
}

export function addRoom(scene: Scene, storeyId: string, points: XY[], defaults: Defaults): string {
  const { storey } = must(scene, storeyId)
  const room = newRoom(points, nextName(storey!.rooms.map((r) => r.name), "Room"), defaults)
  storey!.rooms.push(room)
  return room.id
}

/** Divide the room under the middle of the line p–q with a new wall. */
export function partition(scene: Scene, storeyId: string, p: XY, q: XY, defaults: Defaults): string {
  const { storey } = must(scene, storeyId)
  for (const room of storey!.rooms) {
    const cuts = cut(corners(room), p, q)
    if (!cuts) continue
    const [first, second] = cuts.toSorted((a, b) => a.edge - b.edge || a.at - b.at) as [(typeof cuts)[0], (typeof cuts)[0]]
    if (first.edge === second.edge) continue

    const all = edges(room)
    // Cut a wall in two, sharing out its openings. A cut at a corner leaves the wall whole.
    const halves = ({ edge, at, point }: typeof first): [Wall | null, Wall] => {
      const { wall, length } = all[edge]!
      if (at < 0.1) return [null, wall]
      if (length - at < 0.1) return [wall, { ...wall, id: id(), start: point, openings: [] }]
      if (wall.openings.some((o) => o.offset_m < at && o.offset_m + o.width_m > at)) {
        throw new CantDo("A window or door is in the way. Move it, or place the wall beside it.")
      }
      return [
        { ...wall, openings: wall.openings.filter((o) => o.offset_m < at) },
        {
          ...wall,
          id: id(),
          start: rounded(point),
          openings: wall.openings.filter((o) => o.offset_m >= at).map((o) => ({ ...o, offset_m: o.offset_m - at })),
        },
      ]
    }
    const [firstBefore, firstAfter] = halves(first)
    const [secondBefore, secondAfter] = halves(second)
    const divider = (start: XY): Wall => ({ id: id(), start, construction_id: defaults.partition ?? defaults.wall!, openings: [] })
    const walls = room.walls
    const between = [firstAfter, ...walls.slice(first.edge + 1, second.edge), secondBefore].filter((w) => w !== null)
    const outer = [
      ...walls.slice(0, first.edge),
      ...(firstBefore ? [firstBefore] : []),
      divider(firstAfter.start),
      secondAfter,
      ...walls.slice(second.edge + 1),
    ]
    const inner = [...between, divider(secondAfter.start)]
    const small = (part: Wall[]) => part.length < 3 || signedArea(part.map((w) => w.start)) < 0.5
    if (small(outer) || small(inner)) throw new CantDo("That would leave a sliver. Draw the wall further in.")
    const made: Room = { ...structuredClone(plain(room)), id: id(), name: nextName(storey!.rooms.map((r) => r.name), "Room"), walls: inner }
    room.walls = outer
    storey!.rooms.push(made)
    return made.id
  }
  throw new CantDo("Draw the wall across a room, from one side to the other.")
}

const plain = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

export function addOpening(scene: Scene, wallId: string, at: number, kind: Opening["kind"], defaults: Defaults): string {
  const { storey, room, wall } = must(scene, wallId)
  const length = edges(room!).find((e) => e.wall.id === wallId)!.length
  const width = Math.min(kind === "window" ? 1.5 : 0.9, Math.floor((length - 0.1) * 10) / 10)
  if (width < 0.4) throw new CantDo("This wall is too short for that.")
  const [sill, height] = kind === "window" ? [0.9, 1.2] : [0, 2.1]
  if (sill + height > storey!.height_m) throw new CantDo("This storey is too low for that.")
  const offset = Math.min(Math.max(at - width / 2, 0), length - width)
  const opening: Opening = {
    id: id(),
    kind,
    offset_m: Math.round(offset * 20) / 20,
    width_m: width,
    height_m: height,
    sill_m: sill,
    construction_id: defaults[kind]!,
    frame: kind === "window" ? "aluminium" : "none",
    overhang_m: 0,
    fin_m: 0,
    blind: "none",
  }
  opening.offset_m = Math.min(opening.offset_m, length - width)
  wall!.openings.push(opening)
  return opening.id
}

function fresh<T extends Building | Storey | Room>(part: T): T {
  const copy = plain(part)
  const renew = (value: unknown): void => {
    if (Array.isArray(value)) value.forEach(renew)
    else if (value && typeof value === "object") {
      if ("id" in value) value.id = id()
      Object.values(value).forEach(renew)
    }
  }
  renew(copy)
  return copy
}

/** A new storey on top, or a basement below, with the same rooms as its neighbour. */
export function addStorey(scene: Scene, buildingId: string, where: "above" | "below"): string {
  const { building } = must(scene, buildingId)
  const beside = where === "above" ? building.storeys.at(-1)! : building.storeys[0]!
  const storey = fresh(beside)
  storey.level = beside.level + (where === "above" ? 1 : -1)
  storey.name = storeyName(storey.level)
  if (where === "below") storey.rooms.forEach((r) => r.walls.forEach((w) => (w.openings = [])))
  else storey.rooms.forEach((r) => r.walls.forEach((w) => (w.openings = w.openings.filter((o) => o.kind !== "door" || inner(storey, w.id)))))
  if (where === "above") building.storeys.push(storey)
  else building.storeys.unshift(storey)
  return storey.id
}

/** Doors to the outside stay on the ground floor. */
function inner(storey: Storey, wallId: string): boolean {
  const edge = storey.rooms.flatMap(edges).find((e) => e.wall.id === wallId)!
  return storey.rooms.some((r) => edges(r).some((e) => e.wall.id !== wallId && near(e.a, edge.b) && near(e.b, edge.a)))
}

export function remove(scene: Scene, wanted: string): void {
  const without = <T extends { id: string }>(list: T[]) => list.splice(list.findIndex((x) => x.id === wanted), 1)
  if (scene.objects.some((o) => o.id === wanted)) return void without(scene.objects)
  const { building, storey, room, wall, opening } = must(scene, wanted)
  if (opening) without(wall!.openings)
  else if (wall) throw new CantDo("A room needs all its walls. Drag a corner to change its shape, or remove the room.")
  else if (room) without(storey!.rooms)
  else if (storey) {
    if (building.storeys.length === 1) throw new CantDo("A building needs at least one storey. Remove the building instead.")
    const [first, last] = [building.storeys[0]!, building.storeys.at(-1)!]
    if (storey.id !== first.id && storey.id !== last.id) {
      building.storeys.filter((s) => s.level > storey.level).forEach((s) => lower(s))
    } else if (storey.id === first.id && storey.level >= 0) building.storeys.slice(1).forEach((s) => lower(s))
    without(building.storeys)
  } else without(scene.buildings)
}

function lower(storey: Storey) {
  if (storey.name === storeyName(storey.level)) storey.name = storeyName(storey.level - 1)
  storey.level -= 1
}

export function duplicateBuilding(scene: Scene, buildingId: string): string {
  const { building } = must(scene, buildingId)
  const copy = fresh(building)
  const points = building.storeys.flatMap((s) => s.rooms.flatMap(corners))
  const width = Math.max(...points.map((p) => p[0])) - Math.min(...points.map((p) => p[0]))
  copy.position = rounded(toSite(building, [width + 3, 0]))
  copy.name = nextName(scene.buildings.map((b) => b.name), "Building")
  scene.buildings.push(copy)
  return copy.id
}

/** Move one corner, and every other corner standing on it, so shared walls stay shared. */
export function moveCorner(scene: Scene, wallId: string, to: XY): void {
  const { storey, wall } = must(scene, wallId)
  const from = wall!.start
  const target = rounded(to)
  for (const room of storey!.rooms) {
    for (const w of room.walls) if (near(w.start, from)) w.start = target
  }
  for (const room of storey!.rooms) keepOpeningsInside(room)
}

function keepOpeningsInside(room: Room) {
  for (const { wall, length } of edges(room)) {
    for (const o of wall.openings) {
      if (o.offset_m + o.width_m > length) o.offset_m = Math.max(0, Math.round((length - o.width_m) * 1e4) / 1e4)
    }
  }
}

/** A rectangular room's length along its first wall and width across it. Null for any other shape. */
export function rectangle(room: Room): { length: number; width: number } | null {
  if (room.walls.length !== 4) return null
  const [a, b, c, d] = corners(room) as [XY, XY, XY, XY]
  const square = near(plus(a, minus(c, b)), d) && Math.abs((b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1])) < 0.02
  return square ? { length: distance(a, b), width: distance(b, c) } : null
}

export function resizeRoom(scene: Scene, roomId: string, length: number, width: number): void {
  const { room } = must(scene, roomId)
  const now = rectangle(room!)
  if (!now) throw new CantDo("Only rectangular rooms can be resized by numbers. Drag the corners instead.")
  const [a, b, c, d] = room!.walls.map((w) => ({ id: w.id, at: w.start })) as [Corner, Corner, Corner, Corner]
  const along = minus(b.at, a.at).map((n) => n / now.length) as XY
  const across = minus(d.at, a.at).map((n) => n / now.width) as XY
  const point = (l: number, w: number): XY => [a.at[0] + along[0] * l + across[0] * w, a.at[1] + along[1] * l + across[1] * w]
  moveCorner(scene, b.id, point(length, 0))
  moveCorner(scene, c.id, point(length, width))
  moveCorner(scene, d.id, point(0, width))
}
type Corner = { id: string; at: XY }

/** Turn a building around the middle of its footprint, not around its origin. */
export function rotateBuilding(scene: Scene, buildingId: string, degrees: number): void {
  const { building } = must(scene, buildingId)
  const points = building.storeys.flatMap((s) => s.rooms.flatMap(corners))
  const center = points.length ? times(points) : ([0, 0] as XY)
  const before = toSite(building, center)
  building.rotation_deg = ((((degrees + 180) % 360) + 360) % 360) - 180
  building.position = rounded(plus(building.position, minus(before, toSite(building, center))))
}

function times(points: XY[]): XY {
  const [xs, ys] = [points.map((p) => p[0]), points.map((p) => p[1])]
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]
}

/** Stretch every storey. Windows and doors keep their size and their relative place. */
export function scaleBuilding(scene: Scene, buildingId: string, factor: number): void {
  const { building } = must(scene, buildingId)
  if (!(factor > 0)) throw new CantDo("The scale must be more than zero.")
  for (const room of building.storeys.flatMap((s) => s.rooms)) {
    const widths = edges(room)
    widths.forEach(({ wall, length }) =>
      wall.openings.forEach((o) => {
        const center = ((o.offset_m + o.width_m / 2) / length) * length * factor
        o.offset_m = Math.max(0, Math.round((center - o.width_m / 2) * 1e4) / 1e4)
      }),
    )
    room.walls.forEach((w) => (w.start = rounded([w.start[0] * factor, w.start[1] * factor])))
    keepOpeningsInside(room)
  }
}

/** Height of each storey's floor above the site's ground level. */
export function elevations(building: Building): Map<string, number> {
  const result = new Map<string, number>()
  let up = building.base_m
  for (const storey of building.storeys.filter((s) => s.level >= 0)) {
    result.set(storey.id, up)
    up += storey.height_m
  }
  let down = building.base_m
  for (const storey of building.storeys.filter((s) => s.level < 0).reverse()) {
    down -= storey.height_m
    result.set(storey.id, down)
  }
  return result
}

export function rectangleBetween(a: XY, b: XY): XY[] {
  return [[Math.min(a[0], b[0]), Math.min(a[1], b[1])], [Math.max(a[0], b[0]), Math.min(a[1], b[1])],
    [Math.max(a[0], b[0]), Math.max(a[1], b[1])], [Math.min(a[0], b[0]), Math.max(a[1], b[1])]] // prettier-ignore
}

export { toBuilding }
