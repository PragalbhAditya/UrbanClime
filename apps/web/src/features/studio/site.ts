/** Things on the site: ground, roads and paths, trees and structures. Edits work on a draft, as in model.ts. */
import { anticlockwise, distance, plus, rounded, signedArea, type Scene, type XY } from "./plan"

export type SiteObject = Scene["objects"][number]
export type SiteKind = SiteObject["kind"]
export type Surfaces = Record<string, string> // the material each kind starts with

type Entry = { kind: SiteKind; shape: SiteObject["shape"]; label: string; group: "Ground" | "Lines" | "Things" }
export const SITE_KINDS: Entry[] = [
  { kind: "lawn", shape: "area", label: "Lawn", group: "Ground" },
  { kind: "garden", shape: "area", label: "Garden", group: "Ground" },
  { kind: "paving", shape: "area", label: "Paving", group: "Ground" },
  { kind: "parking", shape: "area", label: "Parking", group: "Ground" },
  { kind: "water", shape: "area", label: "Water", group: "Ground" },
  { kind: "pool", shape: "area", label: "Pool", group: "Ground" },
  { kind: "road", shape: "strip", label: "Road", group: "Lines" },
  { kind: "footpath", shape: "strip", label: "Footpath", group: "Lines" },
  { kind: "driveway", shape: "strip", label: "Driveway", group: "Lines" },
  { kind: "boundary_wall", shape: "strip", label: "Boundary wall", group: "Lines" },
  { kind: "tree", shape: "tree", label: "Tree", group: "Things" },
  { kind: "structure", shape: "block", label: "Structure", group: "Things" },
  { kind: "canopy", shape: "block", label: "Canopy", group: "Things" },
  { kind: "solar_carport", shape: "block", label: "Solar carport", group: "Things" },
  { kind: "seating", shape: "block", label: "Seating", group: "Things" },
  { kind: "street_furniture", shape: "block", label: "Street furniture", group: "Things" },
]
export const siteKind = (kind: string) => SITE_KINDS.find((k) => k.kind === kind)

/** Starting sizes in metres. They are only a place to begin; every one can be changed. */
const WIDTHS = { road: 6, footpath: 1.5, driveway: 3, boundary_wall: 0.23 }
const BLOCKS = {
  structure: { length_m: 4, width_m: 3, height_m: 3, clearance_m: 0 },
  canopy: { length_m: 4, width_m: 3, height_m: 2.8, clearance_m: 2.6 },
  solar_carport: { length_m: 5.5, width_m: 5, height_m: 2.7, clearance_m: 2.5 },
  seating: { length_m: 1.8, width_m: 0.5, height_m: 0.45, clearance_m: 0 },
  street_furniture: { length_m: 0.5, width_m: 0.5, height_m: 1, clearance_m: 0 },
}
const NEW_TREE = { height_m: 6, crown_m: 4, crown_base_m: 2, light_through: 0.03 } // light: SOLWEIG's default

export const findObject = (scene: Scene, id: string | undefined) => scene.objects.find((o) => o.id === id)

export function addObject(scene: Scene, kind: SiteKind, points: XY[], surfaces: Surfaces): string {
  const { shape, label } = siteKind(kind)!
  let n = 1
  while (scene.objects.some((o) => o.name === `${label} ${n}`)) n++
  const common = { id: crypto.randomUUID(), kind, name: `${label} ${n}` }
  const material_id = surfaces[kind]!
  const at = rounded(points[0]!)
  const line = points.map(rounded)
  const made = {
    area: () => ({ shape, points: anticlockwise(line), material_id }),
    strip: () => ({ shape, points: line, width_m: WIDTHS[kind as "road"], height_m: kind === "boundary_wall" ? 1.8 : 0, material_id }),
    tree: () => ({ shape, position: at, ...NEW_TREE }),
    block: () => ({ shape, position: at, rotation_deg: 0, ...BLOCKS[kind as "canopy"], material_id }),
  }[shape]()
  scene.objects.push({ ...common, ...made } as SiteObject)
  return common.id
}

/** For adding without drawing: a sensible outline, line or point in the middle of the site. */
export function startingPoints(kind: SiteKind): XY[] {
  const { shape } = siteKind(kind)!
  if (shape === "area") return [[-3, -2], [3, -2], [3, 2], [-3, 2]]
  return shape === "strip" ? [[-5, 0], [5, 0]] : [[0, 0]]
}

export function moveObject(object: SiteObject, by: XY): void {
  if ("points" in object) object.points = object.points.map((p) => rounded(plus(p, by)))
  else object.position = rounded(plus(object.position, by))
}

export function duplicateObject(scene: Scene, id: string): string {
  const original = findObject(scene, id)!
  const copy = { ...structuredClone(JSON.parse(JSON.stringify(original)) as SiteObject), id: crypto.randomUUID() }
  moveObject(copy, [2, 2])
  scene.objects.push(copy)
  return copy.id
}

/** Where it stands, or the first point of its outline. */
export const anchor = (object: SiteObject): XY => ("points" in object ? object.points[0]! : object.position)

export const lineLength = (points: XY[]) => points.slice(1).reduce((sum, p, i) => sum + distance(points[i]!, p), 0)

/** Ground covered, in m². A strip's bends count once inside and are rounded outside, as in app/scene.py. */
export function groundArea(object: SiteObject): number {
  if (object.shape === "area") return Math.abs(signedArea(object.points))
  if (object.shape === "tree") return (Math.PI * object.crown_m ** 2) / 4
  if (object.shape === "block") return object.length_m * object.width_m
  const half = object.width_m / 2
  let area = lineLength(object.points) * object.width_m
  object.points.slice(1, -1).forEach((at, i) => {
    const [before, after] = [object.points[i]!, object.points[i + 2]!]
    const turn = Math.abs(Math.atan2(after[1] - at[1], after[0] - at[0]) - Math.atan2(at[1] - before[1], at[0] - before[0]))
    const bend = Math.min(turn, 2 * Math.PI - turn)
    area += half ** 2 * (bend / 2 - Math.tan(bend / 2)) // ponytail: exact while bends are further apart than the width
  })
  return area
}
