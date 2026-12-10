import { describe, expect, it } from 'vitest'
import { deltaColor, luminance, seqColor, simulate, tempColor } from './colors'

const steps = Array.from({ length: 21 }, (_, i) => i / 20)

describe('colour scales', () => {
  it('temperature luminance rises monotonically with heat', () => {
    const L = steps.map(t => luminance(tempColor(t)))
    for (let i = 1; i < L.length; i++) expect(L[i]).toBeGreaterThan(L[i - 1])
  })
  it.each(['protanopia', 'deuteranopia', 'tritanopia'] as const)('stays ordered for %s (Machado 2009 simulation)', kind => {
    const L = steps.map(t => luminance(simulate(tempColor(t), kind)))
    for (let i = 1; i < L.length; i++) expect(L[i]).toBeGreaterThan(L[i - 1])
  })
  it('index scale (viridis) luminance rises monotonically', () => {
    const L = steps.map(t => luminance(seqColor(t)))
    for (let i = 1; i < L.length; i++) expect(L[i]).toBeGreaterThan(L[i - 1])
  })
  it('delta scale is blue for cooling, near-white at zero, red for warming', () => {
    const [r0, g0, b0] = deltaColor(0.5)
    expect(Math.min(r0, g0, b0)).toBeGreaterThan(235)
    const cool = deltaColor(0.1), warm = deltaColor(0.9)
    expect(cool[2]).toBeGreaterThan(cool[0])
    expect(warm[0]).toBeGreaterThan(warm[2])
  })
  it.each(['protanopia', 'deuteranopia'] as const)('delta arms stay distinguishable for %s', kind => {
    const a = luminance(simulate(deltaColor(0.15), kind)), b = luminance(simulate(deltaColor(0.85), kind))
    const cool = simulate(deltaColor(0.15), kind), warm = simulate(deltaColor(0.85), kind)
    expect(Math.abs(a - b) > 0.02 || Math.abs(cool[2] - warm[2]) > 60).toBe(true)
  })
})
