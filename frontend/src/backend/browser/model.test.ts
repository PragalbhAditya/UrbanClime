import { describe, expect, it } from 'vitest'
import type { Intervention } from '../types'
import { makeCity, NX, NY, PAVED, ROOF, WATER } from './city'
import { applyEdit, baseSurface, DAYS, simulate } from './model'

const city = makeCity(42)
const base = baseSurface(city)
const day = DAYS[0]
const sim = simulate(base, day)
const dense = [...Array(NX * NY).keys()].filter(k => city.fr[ROOF][k] + city.fr[PAVED][k] > 0.7)
const water = [...Array(NX * NY).keys()].filter(k => city.fr[WATER][k] > 0.9)
const mean = (a: Float32Array, idx: number[]) => idx.reduce((s, k) => s + a[k], 0) / idx.length

describe('toy diurnal model sanity', () => {
  it('has dense built and water cells to test', () => {
    expect(dense.length).toBeGreaterThan(50)
    expect(water.length).toBeGreaterThan(50)
  })
  it('water is cooler than dense built-up at midday', () => {
    expect(mean(sim.ts[13], water)).toBeLessThan(mean(sim.ts[13], dense) - 5)
  })
  it('surface temperature peaks between 12:00 and 16:00', () => {
    for (const idx of [dense, water]) {
      const curve = sim.ts.map(a => mean(a, idx))
      const peak = curve.indexOf(Math.max(...curve))
      expect(peak).toBeGreaterThanOrEqual(12)
      expect(peak).toBeLessThanOrEqual(16)
    }
  })
  it('air temperature range is narrower than surface temperature range', () => {
    const range = (arrs: Float32Array[]) => { let lo = Infinity, hi = -Infinity; for (const a of arrs) for (const v of a) { lo = Math.min(lo, v); hi = Math.max(hi, v) } return hi - lo }
    expect(range(sim.ta)).toBeLessThan(range(sim.ts))
  })
})

describe('what-if edits', () => {
  const cells = dense.slice(0, 120).concat([...Array(NX * NY).keys()].filter(k => city.fr[3][k] > 0.5).slice(0, 80))
  const kinds: Intervention[] = ['trees', 'park', 'water', 'cool_roof']
  it.each(kinds)('%s cools and never warms the edited cells', kind => {
    const { s } = applyEdit(base, cells, kind, 0.6)
    const after = simulate(s, day)
    for (let h = 0; h < 24; h++) for (const k of cells) expect(after.ts[h][k]).toBeLessThanOrEqual(sim.ts[h][k] + 1e-9)
    expect(mean(after.ts[14], cells)).toBeLessThan(mean(sim.ts[14], cells) - 0.3)
  })
  it.each(kinds)('stronger %s cools more', kind => {
    const weak = simulate(applyEdit(base, cells, kind, 0.2).s, day)
    const strong = simulate(applyEdit(base, cells, kind, 0.8).s, day)
    expect(mean(strong.ts[14], cells)).toBeLessThan(mean(weak.ts[14], cells))
  })
  it.each(kinds)('%s keeps land-cover fractions summing to 1', kind => {
    const { s } = applyEdit(base, cells, kind, 0.9)
    for (const k of cells) {
      const sum = s.fr.reduce((acc, f) => acc + f[k], 0)
      expect(sum).toBeCloseTo(1, 6)
      for (const f of s.fr) expect(f[k]).toBeGreaterThanOrEqual(-1e-9)
    }
  })
})
