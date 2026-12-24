export type Polygon = { type: "Polygon"; coordinates: number[][][] }

/** West, south, east, north. */
export function extent(points: number[][]): [number, number, number, number] {
  const xs = points.map((p) => p[0] ?? 0)
  const ys = points.map((p) => p[1] ?? 0)
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
}

export type Candidate = { name: string; polygon: Polygon }

type Json = { type?: unknown; [key: string]: unknown }

function names(properties: unknown): string | undefined {
  const found = properties as Record<string, unknown> | null | undefined
  return [found?.name, found?.Name, found?.id].find((n) => typeof n === "string" || typeof n === "number")?.toString()
}

/** Every polygon in a GeoJSON file. The API checks each one properly before it is measured or saved. */
export function polygonsIn(text: string): Candidate[] {
  let data: Json
  try {
    data = JSON.parse(text) as Json
  } catch {
    throw new Error("This file isn't valid GeoJSON.")
  }
  const crs = JSON.stringify((data as { crs?: unknown }).crs ?? "")
  if (/EPSG/i.test(crs) && !/EPSG:+4326\b/i.test(crs)) {
    throw new Error("This file uses another coordinate system. Export it again in WGS 84 (EPSG:4326).")
  }
  const found: Candidate[] = []
  const visit = (node: Json | null | undefined, name?: string) => {
    if (!node || typeof node !== "object") return
    if (node.type === "FeatureCollection") (node.features as Json[] | undefined)?.forEach((f) => visit(f))
    else if (node.type === "Feature") visit(node.geometry as Json, names(node.properties))
    else if (node.type === "GeometryCollection") (node.geometries as Json[] | undefined)?.forEach((g) => visit(g, name))
    else if (node.type === "Polygon") add(node.coordinates as number[][][], name)
    else if (node.type === "MultiPolygon") (node.coordinates as number[][][][]).forEach((c) => add(c, name))
  }
  const add = (rings: number[][][], name?: string) =>
    found.push({
      name: name ?? `Shape ${found.length + 1}`,
      polygon: { type: "Polygon", coordinates: rings.map((ring) => ring.map((point) => point.slice(0, 2))) },
    })
  try {
    visit(data)
  } catch {
    throw new Error("This file isn't valid GeoJSON.")
  }
  if (found.length === 0) throw new Error("There is no polygon in this file. A plot needs a closed outline.")
  return found
}
