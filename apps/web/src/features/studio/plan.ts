/** Geometry of a storey, in metres. app/scene.py has the same rules; tests/data/house.json holds both to them. */
import type { Schemas } from "@/services/api"

export type XY = [number, number]
export type Scene = Schemas["Scene"]
export type Building = Schemas["Building"]
export type Storey = Schemas["Storey"]
export type Room = Schemas["Room"]
export type Wall = Schemas["Wall"]
export type Opening = Schemas["Opening"]
export type Stretch = { start: number; end: number; roomId: string | null; wallId: string | null }
export type Hole = { left: number; right: number; low: number; high: number; opening: Opening; own: boolean }

export const TOLERANCE = 0.01

export const minus = (a: XY, b: XY): XY => [a[0] - b[0], a[1] - b[1]]
export const plus = (a: XY, b: XY): XY => [a[0] + b[0], a[1] + b[1]]
export const times = (a: XY, by: number): XY => [a[0] * by, a[1] * by]
export const dot = (a: XY, b: XY) => a[0] * b[0] + a[1] * b[1]
export const cross = (a: XY, b: XY) => a[0] * b[1] - a[1] * b[0]
export const distance = (a: XY, b: XY) => Math.hypot(a[0] - b[0], a[1] - b[1])
export const near = (a: XY, b: XY) => distance(a, b) <= TOLERANCE
export const rounded = ([x, y]: XY): XY => [Math.round(x * 1e4) / 1e4, Math.round(y * 1e4) / 1e4]

/** Positive when the points run anticlockwise seen from above. */
export function signedArea(points: XY[]): number {
  return points.reduce((sum, p, i) => sum + cross(p, points[(i + 1) % points.length]!), 0) / 2
}

export const anticlockwise = (points: XY[]): XY[] => (signedArea(points) < 0 ? [...points].reverse() : points)
export const corners = (room: Room): XY[] => room.walls.map((wall) => wall.start)

export function middle(points: XY[]): XY {
  const area = signedArea(points)
  if (Math.abs(area) < 1e-9) return times(points.reduce(plus, [0, 0]), 1 / Math.max(points.length, 1))
  const [x, y] = points.reduce<XY>((sum, p, i) => {
    const q = points[(i + 1) % points.length]!
    return plus(sum, times(plus(p, q), cross(p, q)))
  }, [0, 0])
  return [x / (6 * area), y / (6 * area)]
}

export function edges(room: Room) {
  return room.walls.map((wall, i) => {
    const b = room.walls[(i + 1) % room.walls.length]!.start
    return { wall, a: wall.start, b, length: distance(wall.start, b) }
  })
}

export const toSite = (building: Building, [x, y]: XY): XY => {
  const turn = (building.rotation_deg * Math.PI) / 180
  return plus(building.position, [x * Math.cos(turn) - y * Math.sin(turn), x * Math.sin(turn) + y * Math.cos(turn)])
}
export const toBuilding = (building: Building, point: XY): XY => {
  const turn = (-building.rotation_deg * Math.PI) / 180
  const [x, y] = minus(point, building.position)
  return [x * Math.cos(turn) - y * Math.sin(turn), x * Math.sin(turn) + y * Math.cos(turn)]
}

/** The compass direction a wall's outer side faces, clockwise from true north. */
export function facing(building: Building, a: XY, b: XY): number {
  const [p, q] = [toSite(building, a), toSite(building, b)]
  return ((Math.atan2(q[1] - p[1], p[0] - q[0]) * 180) / Math.PI + 360) % 360
}

const known = new WeakMap<Storey, Map<string, Stretch[]>>()

/** For every wall on a storey, what is on its other side, from its start to its end. */
export function stretches(storey: Storey): Map<string, Stretch[]> {
  const cached = known.get(storey)
  if (cached) return cached
  const every = storey.rooms.flatMap((room) => edges(room).map((edge) => ({ room, ...edge })))
  const result = new Map<string, Stretch[]>()
  for (const { room, wall, a, b, length } of every) {
    if (length < TOLERANCE) {
      result.set(wall.id, [])
      continue
    }
    const along = times(minus(b, a), 1 / length)
    const shared: Stretch[] = []
    for (const other of every) {
      if (other.room === room) continue
      const [c, d] = [minus(other.a, a), minus(other.b, a)]
      if (Math.max(Math.abs(cross(along, c)), Math.abs(cross(along, d))) > TOLERANCE) continue
      const [start, end] = [Math.max(dot(d, along), 0), Math.min(dot(c, along), length)] // neighbours run the other way
      if (end - start > TOLERANCE) shared.push({ start, end, roomId: other.room.id, wallId: other.wall.id })
    }
    shared.sort((p, q) => p.start - q.start)
    const parts: Stretch[] = []
    let reached = 0
    for (const piece of shared) {
      if (piece.start - reached > TOLERANCE) parts.push({ start: reached, end: piece.start, roomId: null, wallId: null })
      parts.push(piece)
      reached = Math.max(reached, piece.end)
    }
    if (length - reached > TOLERANCE) parts.push({ start: reached, end: length, roomId: null, wallId: null })
    result.set(wall.id, parts)
  }
  known.set(storey, result)
  return result
}

/** Openings in each wall, including those that belong to the room on the other side. */
export function holes(storey: Storey): Map<string, Hole[]> {
  const beyond = stretches(storey)
  const every = new Map(storey.rooms.flatMap((room) => edges(room).map((edge) => [edge.wall.id, edge] as const)))
  const result = new Map<string, Hole[]>([...every.keys()].map((id) => [id, []]))
  for (const { wall, a, b, length } of every.values()) {
    for (const opening of wall.openings) {
      const [left, right] = [opening.offset_m, opening.offset_m + opening.width_m]
      const size = { low: opening.sill_m, high: opening.sill_m + opening.height_m, opening }
      result.get(wall.id)!.push({ left, right, ...size, own: true })
      const part = beyond.get(wall.id)?.find((s) => s.start - TOLERANCE <= left && right <= s.end + TOLERANCE)
      const other = part?.wallId ? every.get(part.wallId) : undefined
      if (!other) continue
      const [along, back] = [times(minus(b, a), 1 / length), times(minus(other.b, other.a), 1 / other.length)]
      const [far, close] = [left, right].map((at) => dot(minus(plus(a, times(along, at)), other.a), back)) as XY
      result.get(other.wall.id)!.push({ left: close, right: far, ...size, own: false })
    }
  }
  return result
}

export function inside(point: XY, points: XY[]): boolean {
  let within = false
  points.forEach((a, i) => {
    const b = points[(i + 1) % points.length]!
    if (a[1] > point[1] !== b[1] > point[1] && point[0] < ((b[0] - a[0]) * (point[1] - a[1])) / (b[1] - a[1]) + a[0]) {
      within = !within
    }
  })
  return within
}

export function crossesItself(points: XY[]): boolean {
  const side = (a: XY, b: XY, c: XY) => Math.sign(cross(minus(b, a), minus(c, a)))
  return points.some((a, i) => {
    const b = points[(i + 1) % points.length]!
    return points.some((c, j) => {
      const d = points[(j + 1) % points.length]!
      if (j <= i + 1 || (i === 0 && j === points.length - 1)) return false
      return side(a, b, c) !== side(a, b, d) && side(c, d, a) !== side(c, d, b)
    })
  })
}

/** Where a straight line through p and q cuts the outline, on either side of the middle of p and q. */
export function cut(points: XY[], p: XY, q: XY): { edge: number; at: number; point: XY }[] | null {
  const center = times(plus(p, q), 0.5)
  const length = distance(p, q)
  if (length < TOLERANCE || !inside(center, points)) return null
  const along = times(minus(q, p), 1 / length)
  let [before, after]: ({ edge: number; at: number; point: XY; t: number } | null)[] = [null, null]
  points.forEach((a, edge) => {
    const side = minus(points[(edge + 1) % points.length]!, a)
    const turn = cross(along, side)
    if (Math.abs(turn) < 1e-9) return
    const t = cross(minus(a, center), side) / turn
    const share = cross(minus(a, center), along) / turn
    if (share < -1e-9 || share >= 1 - 1e-9) return // the end of one wall is the start of the next
    const hit = { edge, at: share * Math.hypot(...side), point: plus(center, times(along, t)), t }
    if (t < 0 && (!before || t > before.t)) before = hit
    if (t >= 0 && (!after || t < after.t)) after = hit
  })
  return before && after ? [before, after] : null
}

/** Pull a point to something useful nearby: a corner first, then a wall, then the last point's axes, then the grid. */
export function snap(point: XY, to: { points: XY[]; lines: [XY, XY][]; from?: XY; reach: number; step: number }): XY {
  const closest = to.points
    .map((p) => ({ p, d: distance(p, point) }))
    .filter(({ d }) => d <= to.reach)
    .sort((a, b) => a.d - b.d)[0]
  if (closest) return closest.p
  const grid = (n: number) => Math.round(n / to.step) * to.step
  let [x, y] = point
  const straight: [boolean, boolean] = [false, false]
  if (to.from && Math.abs(x - to.from[0]) <= to.reach) [x, straight[0]] = [to.from[0], true]
  if (to.from && Math.abs(y - to.from[1]) <= to.reach) [y, straight[1]] = [to.from[1], true]
  for (const [a, b] of to.lines) {
    const length = distance(a, b)
    if (length < TOLERANCE) continue
    const along = times(minus(b, a), 1 / length)
    const t = dot(minus([x, y], a), along)
    if (t < 0 || t > length || Math.abs(cross(along, minus([x, y], a))) > to.reach) continue
    // On the wall, still keep to the last point's axis when that crosses it.
    if (straight[0] && Math.abs(along[0]) > 1e-6) return rounded(plus(a, times(along, (x - a[0]) / along[0])))
    if (straight[1] && Math.abs(along[1]) > 1e-6) return rounded(plus(a, times(along, (y - a[1]) / along[1])))
    return rounded(plus(a, times(along, Math.min(grid(t), length))))
  }
  return rounded([straight[0] ? x : grid(x), straight[1] ? y : grid(y)])
}
