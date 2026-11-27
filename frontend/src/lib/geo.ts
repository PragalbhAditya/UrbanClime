import type { LatLng } from '../backend/types'

/** Point-in-polygon (ray casting) on [lat, lng]. */
export function inside(p: LatLng, ring: LatLng[]): boolean {
  let hit = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [yi, xi] = ring[i], [yj, xj] = ring[j]
    if ((yi > p[0]) !== (yj > p[0]) && p[1] < ((xj - xi) * (p[0] - yi)) / (yj - yi) + xi) hit = !hit
  }
  return hit
}

/** Polygon area in km² (local equirectangular projection; fine at city scale). */
export function areaKm2(ring: LatLng[]): number {
  if (ring.length < 3) return 0
  const lat0 = (ring.reduce((s, p) => s + p[0], 0) / ring.length) * Math.PI / 180
  const ky = 110.574, kx = 111.32 * Math.cos(lat0)
  let a = 0
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) a += (ring[j][1] * kx) * (ring[i][0] * ky) - (ring[i][1] * kx) * (ring[j][0] * ky)
  return Math.abs(a) / 2
}

/** GeoJSON Polygon (lon, lat) from a [lat, lng] ring. */
export function toGeoJSON(ring: LatLng[]) {
  const coords = ring.map(([la, ln]) => [ln, la])
  coords.push(coords[0])
  return { type: 'Polygon' as const, coordinates: [coords] }
}
