/** Colour scales. Temperature: perceptually uniform 'inferno' (luminance rises monotonically with heat,
 *  colour-blind safe). Delta: diverging blue (cooling) – white (0) – red (warming), symmetric around zero.
 *  Ranges are fixed per day and variable, so the hour slider never makes the colours flicker. */
export type RGB = [number, number, number]

// matplotlib inferno, sampled, trimmed at the dark end so the coolest cells stay visible over the base map.
const INFERNO: RGB[] = [
  [40, 11, 84], [65, 10, 104], [89, 13, 110], [112, 22, 110], [135, 33, 107], [157, 43, 101], [179, 54, 91],
  [199, 67, 79], [216, 83, 65], [231, 101, 50], [242, 123, 34], [249, 148, 18], [252, 174, 18], [250, 201, 44],
  [245, 228, 87],
]
// ColorBrewer RdBu (reversed: blue = negative)
const RDBU: RGB[] = [
  [5, 48, 97], [33, 102, 172], [67, 147, 195], [146, 197, 222], [209, 229, 240], [247, 247, 247],
  [253, 219, 199], [244, 165, 130], [214, 96, 77], [178, 24, 43], [103, 0, 31],
]

function lerp(stops: RGB[], t: number): RGB {
  const x = Math.min(Math.max(t, 0), 1) * (stops.length - 1)
  const i = Math.min(Math.floor(x), stops.length - 2)
  const f = x - i
  const a = stops[i], b = stops[i + 1]
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f].map(Math.round) as RGB
}

// viridis, sampled: indices (HVI, data quality, stability). A different hue path from inferno so an index map is never
// mistaken for a temperature map.
const VIRIDIS: RGB[] = [
  [68, 1, 84], [72, 36, 117], [65, 68, 135], [53, 95, 141], [42, 120, 142], [33, 145, 140], [34, 168, 132],
  [68, 191, 112], [122, 209, 81], [189, 223, 38], [253, 231, 37],
]

export const tempColor = (t: number) => lerp(INFERNO, t)
export const deltaColor = (t: number) => lerp(RDBU, t)
export const seqColor = (t: number) => lerp(VIRIDIS, t)
export const COLOR = { temp: tempColor, delta: deltaColor, seq: seqColor }
/** Okabe–Ito: unordered categories (e.g. which HVI component dominates). */
export const OKABE: RGB[] = [[230, 159, 0], [86, 180, 233], [204, 121, 167], [0, 158, 115], [240, 228, 66], [213, 94, 0]]

/** 256-entry lookup tables, RGBA. */
export function lut(kind: Scale['kind']): Uint8ClampedArray {
  const out = new Uint8ClampedArray(256 * 4)
  for (let i = 0; i < 256; i++) {
    const [r, g, b] = COLOR[kind](i / 255)
    out.set([r, g, b, 255], i * 4)
  }
  return out
}

/** unit defaults to °C. cats: value v (an integer) is drawn as cats[v]; min/max are then unused. */
export interface Scale { kind: 'temp' | 'delta' | 'seq'; min: number; max: number; unit?: string; cats?: { label: string; rgb: RGB }[]; note?: string }

/** n evenly spaced colours of a scale, for ordered categories (e.g. HVI Very low … Very high). */
export const steps = (n: number, kind: Scale['kind'] = 'seq') => Array.from({ length: n }, (_, i) => COLOR[kind](n === 1 ? 1 : i / (n - 1)))

export function deltaScale(values: ArrayLike<number>[]): Scale {
  let m = 0
  for (const arr of values) for (let i = 0; i < arr.length; i++) if (Number.isFinite(arr[i])) m = Math.max(m, Math.abs(arr[i]))
  const r = Math.max(0.5, Math.ceil(m * 2) / 2)
  return { kind: 'delta', min: -r, max: r }
}

/** WCAG relative luminance of an sRGB colour. */
export function luminance([r, g, b]: RGB): number {
  const lin = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 }
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}

/** Machado et al. (2009) colour-vision-deficiency simulation, severity 1.0 (applied in linear RGB). */
const CVD: Record<string, number[]> = {
  protanopia: [0.152286, 1.052583, -0.204868, 0.114503, 0.786281, 0.099216, -0.003882, -0.048116, 1.051998],
  deuteranopia: [0.367322, 0.860646, -0.227968, 0.280085, 0.672501, 0.047413, -0.01182, 0.04294, 0.968881],
  tritanopia: [1.255528, -0.076749, -0.178779, -0.078411, 0.930809, 0.147602, 0.004733, 0.691367, 0.3039],
}
export function simulate(rgb: RGB, kind: keyof typeof CVD): RGB {
  const toLin = (c: number) => { const s = c / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 }
  const toS = (c: number) => 255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)
  const [r, g, b] = rgb.map(toLin)
  const m = CVD[kind]
  return [m[0] * r + m[1] * g + m[2] * b, m[3] * r + m[4] * g + m[5] * b, m[6] * r + m[7] * g + m[8] * b]
    .map(c => Math.round(Math.min(255, Math.max(0, toS(Math.min(1, Math.max(0, c))))))) as RGB
}

export const cssGradient = (kind: Scale['kind']) =>
  `linear-gradient(to right, ${Array.from({ length: 11 }, (_, i) => {
    const [r, g, b] = COLOR[kind](i / 10)
    return `rgb(${r},${g},${b}) ${i * 10}%`
  }).join(', ')})`
