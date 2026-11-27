import { describe, expect, it } from 'vitest'
import { blockZones, rankZones, zoneTable } from './zones'

const ny = 30, nx = 40
const z = blockZones(ny, nx, (r, c) => [25.6 - r * 0.001, 85.1 + c * 0.001])
const n = ny * nx
const ts = Float32Array.from({ length: n }, (_, k) => 30 + (k % nx) * 0.2 + Math.floor(k / nx) * 0.05)
const ta = ts.map(v => v - 4)
const pop = Float32Array.from({ length: n }, (_, k) => (k * 37) % 100)
const vuln = pop.map(p => p * 0.1)
const land = new Float32Array(n).fill(1)
for (let r = 0; r < 10; r++) for (let c = 0; c < 10; c++) land[r * nx + c] = 0.2     // zone R00C00 mostly river

describe('zones', () => {
  const rows = zoneTable(z, ts, ta, pop, vuln, land)
  it('excludes mostly-river zones', () => {
    expect(rows.map(r => r.zoneId)).not.toContain('R00C00')
    expect(rows).toHaveLength(z.ids.length - 1)
  })
  it('keeps risk between 0 and 100', () => {
    for (const r of rows) { expect(r.risk).toBeGreaterThanOrEqual(0); expect(r.risk).toBeLessThanOrEqual(100) }
    expect(Math.max(...rows.map(r => r.risk))).toBeGreaterThan(0)
  })
  it('ranks by temperature and by risk in descending order', () => {
    const t = rankZones(rows, 'temperature', 20)
    expect(t.map(r => r.rank)).toEqual([...Array(Math.min(20, rows.length)).keys()].map(i => i + 1))
    for (let i = 1; i < t.length; i++) expect(t[i - 1].meanTs).toBeGreaterThanOrEqual(t[i].meanTs)
    const k = rankZones(rows, 'risk')
    for (let i = 1; i < k.length; i++) expect(k[i - 1].risk).toBeGreaterThanOrEqual(k[i].risk)
  })
  it('handles all-equal temperatures without NaN', () => {
    const flat = zoneTable(z, new Float32Array(n).fill(35), new Float32Array(n).fill(33), pop, vuln, land)
    expect(flat.every(r => r.risk === 0)).toBe(true)
  })
})
