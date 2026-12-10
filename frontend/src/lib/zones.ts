import type { LatLng, ZoneRow } from '../backend/types'

/** 1 km zones (10 x 10 cells), ranking and heat risk.
 *  risk = 100 · t · √p, t = zone mean Ts normalised across zones, p = exposed population / largest zone's,
 *  exposed = residents + w · vulnerable residents (under-5 and older: 60+ HRSL, 65+ WorldPop), w = 1. Zones < 50 % land are excluded. */
export const RISK_FORMULA =
  'risk = 100 × t × √p, where t = (zone mean Ts − lowest zone mean) / (highest − lowest) and p = exposed population ÷ the largest zone’s. Exposed population = residents + vulnerable residents (under-5 and older residents count twice).'

export interface ZoneDef { labels: Int32Array; ids: string[]; names: string[]; polygons: LatLng[][] }

export function blockZones(ny: number, nx: number, cellLatLng: (r: number, c: number) => LatLng, block = 10): ZoneDef {
  const rows = Math.ceil(ny / block), cols = Math.ceil(nx / block)
  const labels = new Int32Array(ny * nx)
  for (let r = 0; r < ny; r++) for (let c = 0; c < nx; c++) labels[r * nx + c] = Math.floor(r / block) * cols + Math.floor(c / block)
  const ids: string[] = [], names: string[] = [], polygons: LatLng[][] = []
  for (let zr = 0; zr < rows; zr++) for (let zc = 0; zc < cols; zc++) {
    const id = `R${String(zr).padStart(2, '0')}C${String(zc).padStart(2, '0')}`
    ids.push(id)
    names.push(`Block ${id.slice(0, 3)}-${id.slice(3)}`)
    const r0 = zr * block, c0 = zc * block, r1 = Math.min(r0 + block, ny), c1 = Math.min(c0 + block, nx)
    polygons.push([cellLatLng(r0, c0), cellLatLng(r0, c1), cellLatLng(r1, c1), cellLatLng(r1, c0)])
  }
  return { labels, ids, names, polygons }
}

export function zoneTable(z: ZoneDef, ts: ArrayLike<number>, ta: ArrayLike<number>, pop: ArrayLike<number>,
  vuln: ArrayLike<number>, land: ArrayLike<number>, minLand = 0.5, wVuln = 1): Omit<ZoneRow, 'rank'>[] {
  const n = z.ids.length
  const sum = new Float64Array(n), sumTa = new Float64Array(n), cnt = new Float64Array(n), peak = new Float64Array(n).fill(-Infinity)
  const P = new Float64Array(n), V = new Float64Array(n), L = new Float64Array(n)
  for (let i = 0; i < z.labels.length; i++) {
    const k = z.labels[i]
    if (k < 0 || !Number.isFinite(ts[i])) continue
    sum[k] += ts[i]; sumTa[k] += ta[i]; cnt[k]++; L[k] += land[i]
    if (ts[i] > peak[k]) peak[k] = ts[i]
    P[k] += pop[i]; V[k] += vuln[i]
  }
  const keep = [...Array(n).keys()].filter(k => cnt[k] > 0 && L[k] / cnt[k] >= minLand)
  if (!keep.length) return []
  const mean = (k: number) => sum[k] / cnt[k]
  const lo = Math.min(...keep.map(mean)), hi = Math.max(...keep.map(mean))
  const E = (k: number) => P[k] + wVuln * V[k]
  const eMax = Math.max(...keep.map(E))
  return keep.map(k => {
    const t = hi > lo ? (mean(k) - lo) / (hi - lo) : 0
    const p = eMax > 0 ? E(k) / eMax : 0
    return {
      zoneId: z.ids[k], name: z.names[k], meanTs: mean(k), peakTs: peak[k], meanTa: sumTa[k] / cnt[k],
      population: Math.round(P[k]), exposed: Math.round(E(k)), risk: 100 * t * Math.sqrt(p), polygon: z.polygons[k],
    }
  })
}

export function rankZones(rows: Omit<ZoneRow, 'rank'>[], by: 'temperature' | 'risk', n?: number): ZoneRow[] {
  const key = by === 'risk' ? 'risk' : 'meanTs'
  const sorted = [...rows].sort((a, b) => b[key] - a[key] || a.zoneId.localeCompare(b.zoneId))
  return sorted.slice(0, n ?? sorted.length).map((r, i) => ({ rank: i + 1, ...r }))
}
