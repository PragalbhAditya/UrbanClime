import { extent } from "@/lib/geojson"
import type { Schemas } from "@/services/api"

export type Kind = Schemas["FeatureKind"]
export type Feature = Schemas["FeatureOut"]
export type DrawShape = "point" | "linestring" | "polygon"

/** Amber is missing on purpose: in UrbanClime it only ever means the sun. */
export const KINDS: Record<Kind, { label: string; one: string; color: string; draw: DrawShape }> = {
  building: { label: "Buildings", one: "Building", color: "#5f7278", draw: "polygon" },
  road: { label: "Roads", one: "Road", color: "#83898f", draw: "linestring" },
  footpath: { label: "Footpaths", one: "Footpath", color: "#a58d78", draw: "linestring" },
  tree: { label: "Trees", one: "Tree", color: "#2f7d4f", draw: "point" },
  vegetation: { label: "Green areas", one: "Green area", color: "#77ad83", draw: "polygon" },
  water: { label: "Water", one: "Water", color: "#4c8fbd", draw: "polygon" },
  adjacent_plot: { label: "Neighbouring plots", one: "Neighbouring plot", color: "#8a6fae", draw: "polygon" },
  infrastructure: { label: "Infrastructure", one: "Infrastructure", color: "#70584a", draw: "linestring" },
  elevation: { label: "Ground heights", one: "Ground height", color: "#17262b", draw: "point" },
}

export const ALL_KINDS = Object.keys(KINDS) as Kind[]
export const HAS_HEIGHT: Kind[] = ["building", "tree", "infrastructure"]
export const HAS_WIDTH: Kind[] = ["road", "footpath"]

export function middle(geometry: Feature["geometry"]): [number, number] {
  const points: number[][] = []
  const walk = (value: unknown) => {
    if (!Array.isArray(value)) return
    if (typeof value[0] === "number") points.push(value as number[])
    else value.forEach(walk)
  }
  walk(geometry.coordinates)
  const [west, south, east, north] = extent(points)
  return [(west + east) / 2, (south + north) / 2]
}
