/** Contract test: decode REAL API responses written by `make fixtures` (backend sample mode). */
import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { describe, expect, it } from 'vitest'
import { ApiBackend, decode, mapValidation, mapWhatIf } from './api'

const fx = JSON.parse(gunzipSync(readFileSync(new URL('./fixtures/api.json.gz', import.meta.url))).toString())

function fakeFetch(routes: Record<string, unknown>, status = 200): typeof fetch {
  return (async (url: string) => {
    const path = String(url).replace(/^.*\/api\/v1/, '')
    const key = Object.keys(routes).find(k => path.startsWith(k))
    return new Response(JSON.stringify(key ? routes[key] : { code: 'not_found', message: 'nope' }), { status: key ? status : 404 })
  }) as typeof fetch
}

describe('ApiBackend contract', () => {
  it('every response carries data_source and run_id', () => {
    for (const k of ['grid', 'temperature_ts', 'hotspots', 'whatif', 'validation', 'about']) {
      expect(fx[k].data_source).toBe('synthetic')
      expect(fx[k].run_id).toBeTruthy()
    }
  })
  it('loads the grid: fractions sum to ~1, display index covers every cell', async () => {
    const be = new ApiBackend('http://x', fakeFetch({ '/grid': fx.grid }))
    const g = await be.load()
    expect(g.dataSource).toBe('synthetic')
    expect(g.fractions).toHaveLength(6)
    const k = Math.floor(g.ny * g.nx / 2)
    expect(g.fractions.reduce((s, f) => s + f[k], 0)).toBeCloseTo(1, 1)
    expect(Math.max(...g.display.index!)).toBe(g.ny * g.nx - 1)
    expect(g.uncertainty.tsDay).toMatch(/pipeline test/)
  })
  it('decodes int16 temperature envelopes to degC', () => {
    const t = decode(fx.temperature_ts.array)
    expect(t.length).toBe(fx.grid.shape[0] * fx.grid.shape[1])
    const finite = [...t].filter(Number.isFinite)
    expect(Math.min(...finite)).toBeGreaterThan(15)
    expect(Math.max(...finite)).toBeLessThan(75)
  })
  it('maps hotspots, what-if and validation', async () => {
    const be = new ApiBackend('http://x', fakeFetch({ '/grid': fx.grid, '/hotspots': fx.hotspots }))
    const g = await be.load()
    const z = await be.hotspots({ date: '2025-05-20', hour: 14, by: 'temperature', n: 20, scenario: null })
    expect(z[0].rank).toBe(1)
    expect(z[0].polygon[0][0]).toBeGreaterThan(20)          // [lat, lng]
    const w = mapWhatIf(fx.whatif, { date: '2025-05-20', type: 'trees', intensity: 0.4, polygon: [] }, g)
    expect(w.deltaTs).toHaveLength(24)
    expect(w.meanDelta.ts).toBeLessThan(0)
    expect(w.deltaTs[w.peakHour].some(v => v < 0)).toBe(true)
    const v = mapValidation(fx.validation)
    expect(v.notice).toMatch(/SYNTHETIC/)
    expect(v.airport.available).toBe(false)
  })
  it('surfaces API errors with their code and message', async () => {
    const be = new ApiBackend('http://x', fakeFetch({ '/whatif': fx.error_413 }, 413))
    await expect(be.runWhatIf({ date: 'd', type: 'trees', intensity: 0.5, polygon: [[25, 85], [25, 85.1], [25.1, 85.1]] }))
      .rejects.toMatchObject({ status: 413, code: 'too_large' })
  })
})
