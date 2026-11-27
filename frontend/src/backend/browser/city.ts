/** SYNTHETIC Patna-like city for the in-browser demo: 160 x 120 cells of ~100 m on a lat/lon-aligned grid.
 *  River along the north edge, dense core on the south bank, parks, ponds and dry pre-monsoon fields.
 *  Deterministic (seeded). It is NOT Patna data and every screen says so. */
import { mulberry32, valueNoise } from '../../lib/rng'

export const NY = 120
export const NX = 160
export const CENTER = { lat: 25.6, lng: 85.14 }
export const DLAT = 100 / 110574
export const DLNG = 100 / (111320 * Math.cos((CENTER.lat * Math.PI) / 180))
export const BOUNDS: [[number, number], [number, number]] = [
  [CENTER.lat - (NY / 2) * DLAT, CENTER.lng - (NX / 2) * DLNG],
  [CENTER.lat + (NY / 2) * DLAT, CENTER.lng + (NX / 2) * DLNG],
]
export const ROOF = 0, PAVED = 1, TREE = 2, LOWVEG = 3, BARE = 4, WATER = 5

export interface City { fr: Float32Array[]; irrigated: Float32Array; pop: Float32Array; vuln: Float32Array }

export const cellLatLng = (r: number, c: number): [number, number] => [BOUNDS[1][0] - r * DLAT, BOUNDS[0][1] + c * DLNG]

export function makeCity(seed = 42): City {
  const rng = mulberry32(seed)
  const n = NY * NX
  const noise = (cell: number) => valueNoise(rng, NY, NX, cell)
  const n4 = noise(4), n6 = noise(6), n3 = noise(3), n2 = noise(2)
  const ponds = Array.from({ length: 9 }, () => [42 + rng() * 70, 6 + rng() * 148, 0.9 + rng() * 1.3])
  const parks = Array.from({ length: 9 }, () => [40 + rng() * 55, 20 + rng() * 125, 1.3 + rng() * 1.2])
  const fr = Array.from({ length: 6 }, () => new Float32Array(n))
  const irrigated = new Float32Array(n), pop = new Float32Array(n), vuln = new Float32Array(n)
  const dens = new Float32Array(n)
  for (let i = 0; i < NY; i++) for (let j = 0; j < NX; j++) {
    const k = i * NX + j
    const yc = 14 + 4 * Math.sin((2 * Math.PI * j) / 110 + 0.6) + 2 * Math.sin((2 * Math.PI * j) / 37)
    const hw = 7 + 1.5 * Math.sin((2 * Math.PI * j) / 70)
    const bank = yc + hw
    let water = Math.min(1, Math.max(0, hw - Math.abs(i - yc) + 0.5))
    const sand = water > 0 && i > yc && n4[k] > 1.1 ? water : 0
    water -= sand
    for (const [ci, cj, r] of ponds) water = Math.max(water, Math.min(1, Math.max(0, r - Math.hypot(i - ci, j - cj) + 0.5)))
    const land = 1 - water - sand
    const coreI = bank + 14
    const core = 0.92 * Math.exp(-(((j - 98) / 52) ** 2) - ((i - coreI) / 16) ** 2)
    const fabric = 0.45 * Math.exp(-(((i - coreI) / 40) ** 2)) * Math.min(1, Math.max(0, (j - 8) / 12)) * Math.min(1, Math.max(0, (152 - j) / 12))
    const corridor = j > 12 && j < 152 ? 0.6 * Math.exp(-(((i - 78) / 5) ** 2)) : 0
    const colonySE = 0.7 * Math.exp(-(((i - 92) / 15) ** 2) - ((j - 122) / 20) ** 2)
    const colonyW = 0.6 * Math.exp(-(((i - 52) / 13) ** 2) - ((j - 32) / 15) ** 2)
    let B = Math.max(core, fabric, corridor, colonySE, colonyW)
    B = i < bank ? 0 : Math.min(0.92, Math.max(0, B + (B > 0.1 ? 0.08 * n2[k] : 0)))
    const garden = Math.min(1, Math.max(0, 6 - Math.hypot(i - (coreI + 14), j - 70) + 0.5))
    const maidan = Math.min(1, Math.max(0, 4.5 - Math.hypot(i - (bank + 4), j - 104) + 0.5))
    let small = 0
    for (const [ci, cj, r] of parks) small = Math.max(small, Math.min(1, Math.max(0, r - Math.hypot(i - ci, j - cj) + 0.5)))
    B *= 1 - Math.min(1, garden + maidan + small)
    const built = land * B
    const roofShare = B > 0.6 ? 0.55 : 0.45
    const rest = land - built
    const tree = rest * Math.min(0.95, Math.max(0.02, 0.1 + 0.06 * n3[k]) + Math.max(0.85 * garden, 0.5 * small))
    const rest2 = rest - tree
    const grassPark = Math.min(rest2, rest * Math.max(0.85 * maidan, 0.35 * small))
    const dry = Math.min(0.85, Math.max(0.1, 0.42 + 0.22 * n6[k]))
    fr[ROOF][k] = built * roofShare
    fr[PAVED][k] = built * (1 - roofShare)
    fr[TREE][k] = tree
    fr[LOWVEG][k] = grassPark + (rest2 - grassPark) * (1 - dry)
    fr[BARE][k] = (rest2 - grassPark) * dry + sand
    fr[WATER][k] = water
    irrigated[k] = fr[LOWVEG][k] > 0 ? grassPark / fr[LOWVEG][k] : 0
    dens[k] = (built ** 1.4) * (0.4 + B)
  }
  let total = 0
  for (let k = 0; k < n; k++) total += dens[k]
  for (let k = 0; k < n; k++) {
    let s = 0
    for (let c = 0; c < 6; c++) s += fr[c][k]
    for (let c = 0; c < 6; c++) fr[c][k] /= s
    pop[k] = (dens[k] / total) * 1.8e6
    vuln[k] = pop[k] * Math.min(0.2, Math.max(0.08, 0.13 + 0.02 * n4[k]))
  }
  return { fr, irrigated, pop, vuln }
}
