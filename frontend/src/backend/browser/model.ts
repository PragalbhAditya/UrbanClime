/** TOY diurnal model for the in-browser demo (not the calibrated physics model — that runs on the server).
 *  Ts_class(h) = Ta_ref(h) + a_class · S(h − 1.5) + n_class · N(h)
 *    S = solar shape (0 at night, 1 at noon), N = night weight (1 at night, 0 by day).
 *  Class constants are ordered so that every intervention's target surface is never warmer than the surfaces it
 *  replaces (a and n both lower), hence edits can only cool. Ta = Ta_ref + box-blur(0.3 · (Ts − Ta_ref)). */
import type { Intervention } from '../types'
import { BARE, LOWVEG, NX, NY, PAVED, ROOF, TREE, WATER, type City } from './city'

export interface Day { date: string; label: string; tmin: number; tmax: number }
export const DAYS: Day[] = [
  { date: '2025-05-20', label: 'Hot clear pre-monsoon day (synthetic weather)', tmin: 28, tmax: 42 },
  { date: '2025-05-28', label: 'Humid hazy day (synthetic weather)', tmin: 29, tmax: 37 },
  { date: '2025-06-05', label: 'Calm heatwave day and night (synthetic weather)', tmin: 31, tmax: 43.5 },
]

// a: daytime excess at full sun (K); n: night offset (K). Index = class.
export const A = [15, 14, 3, 9, 17, -2]
export const NIGHT = [0.5, 1.5, -1.5, -1.0, -1.2, -1.5]
const IRRIGATED_A = 5, IRRIGATED_N = -1.5

export const solar = (h: number) => Math.max(0, Math.sin((Math.PI * (h - 5.25)) / 13.5))
export const nightWeight = (h: number) => Math.max(0, 1 - 4 * solar(h))

export function taRef(day: Day, h: number): number {
  const { tmin, tmax } = day
  if (h >= 5.5 && h <= 15) return tmin + ((tmax - tmin) * (1 - Math.cos((Math.PI * (h - 5.5)) / 9.5))) / 2
  const hh = h > 15 ? h : h + 24
  return tmin + ((tmax - tmin) * (1 + Math.cos((Math.PI * (hh - 15)) / 14.5))) / 2
}

/** Per-cell surface state the toy model reads (fractions + per-cell modifiers set by edits). */
export interface Surface { fr: Float32Array[]; irrigated: Float32Array; roofA: Float32Array; roofN: Float32Array }

export function baseSurface(city: City): Surface {
  const n = NY * NX
  return { fr: city.fr.map(a => a.slice()), irrigated: city.irrigated.slice(), roofA: new Float32Array(n).fill(A[ROOF]), roofN: new Float32Array(n).fill(NIGHT[ROOF]) }
}

function cellExcess(s: Surface, k: number, sol: number, nw: number): number {
  let e = 0
  for (let c = 0; c < 6; c++) {
    const f = s.fr[c][k]
    if (f <= 0) continue
    let a = A[c], nn = NIGHT[c]
    if (c === ROOF) { a = s.roofA[k]; nn = s.roofN[k] }
    if (c === LOWVEG) { const w = s.irrigated[k]; a = A[c] * (1 - w) + IRRIGATED_A * w; nn = NIGHT[c] * (1 - w) + IRRIGATED_N * w }
    e += f * (a * sol + nn * nw)
  }
  return e
}

function blur(src: Float32Array, out: Float32Array, r = 1) {
  const tmp = new Float32Array(src.length)
  for (let i = 0; i < NY; i++) for (let j = 0; j < NX; j++) {
    let s = 0, c = 0
    for (let d = -r; d <= r; d++) { const jj = j + d; if (jj >= 0 && jj < NX) { s += src[i * NX + jj]; c++ } }
    tmp[i * NX + j] = s / c
  }
  for (let i = 0; i < NY; i++) for (let j = 0; j < NX; j++) {
    let s = 0, c = 0
    for (let d = -r; d <= r; d++) { const ii = i + d; if (ii >= 0 && ii < NY) { s += tmp[ii * NX + j]; c++ } }
    out[i * NX + j] = s / c
  }
}

/** 24 hourly Ts and Ta arrays (deg C) for a day. `cells` limits Ts to a subset (others NaN). */
export function simulate(s: Surface, day: Day): { ts: Float32Array[]; ta: Float32Array[] } {
  const n = NY * NX
  const ts: Float32Array[] = [], ta: Float32Array[] = []
  const ex = new Float32Array(n), bl = new Float32Array(n)
  for (let h = 0; h < 24; h++) {
    const ref = taRef(day, h), sol = solar(h - 1.5), nw = nightWeight(h)
    const t = new Float32Array(n), a = new Float32Array(n)
    for (let k = 0; k < n; k++) { const e = cellExcess(s, k, sol, nw); t[k] = ref + e; ex[k] = 0.3 * e }
    blur(ex, bl, 1)
    for (let k = 0; k < n; k++) a[k] = ref + bl[k]
    ts.push(t); ta.push(a)
  }
  return { ts, ta }
}

function move(fr: Float32Array[], k: number, d: number, sources: number[], target: number) {
  const avail = sources.reduce((s, c) => s + fr[c][k], 0)
  const dd = Math.min(d, avail)
  if (avail <= 0 || dd <= 0) return 0
  for (const c of sources) fr[c][k] -= (fr[c][k] / avail) * dd
  fr[target][k] += dd
  return dd
}

/** Apply an intervention to the covered cells. variant 0 central, 1 low effect (x0.7), 2 high effect (x1.3). */
/** The four measures the in-browser toy model implements; green roofs, depaving and greening need the server model. */
export type BrowserIntervention = Extract<Intervention, 'trees' | 'park' | 'water' | 'cool_roof'>
export const BROWSER_KINDS: readonly BrowserIntervention[] = ['trees', 'park', 'water', 'cool_roof']

export function applyEdit(base: Surface, cells: number[], kind: BrowserIntervention, intensity: number, variant = 0): { s: Surface; notes: string[] } {
  const s: Surface = { fr: base.fr.map(a => a.slice()), irrigated: base.irrigated.slice(), roofA: base.roofA.slice(), roofN: base.roofN.slice() }
  const I = Math.min(1, Math.max(0, intensity * [1, 0.7, 1.3][variant]))
  for (const k of cells) {
    if (kind === 'trees') move(s.fr, k, I * (s.fr[PAVED][k] + s.fr[LOWVEG][k] + s.fr[BARE][k]), [PAVED, LOWVEG, BARE], TREE)
    if (kind === 'water') move(s.fr, k, I * (1 - s.fr[WATER][k]), [ROOF, PAVED, TREE, LOWVEG, BARE], WATER)
    if (kind === 'park') {
      const avail = s.fr[ROOF][k] + s.fr[PAVED][k] + s.fr[LOWVEG][k] + s.fr[BARE][k]
      const L = s.fr[LOWVEG][k], w = s.irrigated[k]
      const d = move(s.fr, k, I * avail, [ROOF, PAVED, LOWVEG, BARE], TREE)
      const q = avail > 0 ? d / avail : 0
      s.fr[TREE][k] -= d / 2
      s.fr[LOWVEG][k] += d / 2
      const irr = L * w * (1 - q) + d / 2                      // existing irrigated grass kept + new park grass
      s.irrigated[k] = s.fr[LOWVEG][k] > 0 ? irr / s.fr[LOWVEG][k] : 0
    }
    if (kind === 'cool_roof') {
      s.roofA[k] = A[ROOF] * (1 - 0.45 * I)
      s.roofN[k] = NIGHT[ROOF] - 0.3 * I
    }
  }
  const pct = Math.round(intensity * 100)
  const notes = {
    trees: [`Tree canopy grows by ${pct} % of the paved, grass/crop and bare area inside the shape.`, 'Toy model: trees carry little daytime excess heat (+3 K at full sun) and cool slightly at night.'],
    park: [`${pct} % of the non-tree, non-water area becomes park: half trees, half irrigated grass.`, 'Toy model: irrigated grass +5 K at full sun, trees +3 K; roofs and paving inside the park are removed.'],
    water: [`${pct} % of the land area becomes open water.`, 'Toy model: water stays below air temperature by day and night. The server physics model can show night-time warming over new water; this toy cannot.'],
    cool_roof: [`${pct} % of roofs get a reflective coating: roof daytime excess heat cut by up to ${Math.round(intensity * 45)} %.`],
  }[kind]
  return { s, notes }
}
