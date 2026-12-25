import { along, colorAt, HEAT_RAMP, type Scale } from "@/features/studio/results"

/** What a city heat study leaves behind. The files are written by services/api/worker/engines/city_files.py. */

export type Point = [number, number]
export type Box = [number, number, number, number] // west, south, east, north
type Years = [number, number]

export type Cell = {
  id: string; lon: number; lat: number
  surface_temperature_c: number | null; relative_temperature_c: number | null; looks: number
  ndvi: number | null; ndbi: number | null
  trees: number; grass: number; crops: number; built: number; bare: number; water: number // % of the cell
  people: number; people_per_km2: number
  hottest: boolean; most_people: boolean; least_green: boolean; priority: number | null
  change_c?: number | null; change_error_c?: number | null; change_clear?: boolean // with an earlier period
} // prettier-ignore
export type CellFile = {
  type: "FeatureCollection"
  features: { type: "Feature"; geometry: { type: "Polygon"; coordinates: number[][][] }; properties: Cell }[]
}

export type Summary = {
  area_km2: number; cells: number; cell_m: number; years: Years; passes: number; first_pass: string; last_pass: string; local_time: string
  typical_land_c: number; coolest_5_c: number; hottest_5_c: number; uncertainty_k: number; people: number
  exposure: { from_c: number | null; to_c: number | null; people: number }[]
  by_cover: { cover: string; area_share: number; relative_temperature_c: number }[]
  tree_m2_per_person: number | null; priority_cells: number; priority_people: number
  history: { years: Years; passes: number; typical_land_c: number; compared: number; warmer: number; cooler: number } | null
} // prettier-ignore

export type View = { bounds: Box; width: number; height: number }
export type Dataset = {
  asked: { months: Years }
  view: View & { picture: string; layers: { variable: string; file: string; scale: number }[] }
  variables: { name: string; meaning: string; unit: string; source: string; resolution: string }[]
  sources: { name: string; provider: string; licence: string; credit: string; doi: string | null; accessed: string }[]
  method: { name: string; version: string; formulas: string[] }
  assumptions: string[]
  limits: string[]
}

type Color = readonly [number, number, number]
type Ramp = readonly Color[]
const GREEN: Ramp = [[232, 236, 222], [182, 205, 147], [126, 167, 90], [70, 124, 53], [22, 78, 30]]
const TEALS: Ramp = [[226, 237, 237], [160, 199, 198], [84, 147, 146], [29, 94, 100], [11, 54, 60]]
const SLATE: Ramp = [[234, 237, 237], [187, 196, 199], [138, 151, 156], [89, 104, 110], [41, 56, 62]]
/** Blue is cooler, red is hotter, and the middle is no colour. */
const CHANGE: Ramp = [[31, 95, 153], [143, 175, 204], [231, 234, 234], [214, 149, 136], [165, 48, 31]]
const UNCLEAR: Color = [205, 212, 212]

export type Swatch = { label: string; color: Color }
type Layer = {
  title: string; unit: string; group: "Heat" | "People" | "Land"
  not: string // what it must not be mistaken for
  from: "pixels" | "cells" | "photo"
  ramp?: Ramp; stops?: number[]; beyond?: "both" | "above" // the last colours also stand for everything beyond them
  swatches?: Swatch[]
  read: (value: number, cell?: Cell) => string
} // prettier-ignore

const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 })
export const count = (n: number) => whole.format(n)
const percent = (v: number) => `${v > 0 && v < 1 ? "under 1" : whole.format(v)}%`

/** "2.4 °C cooler". Below half a tenth there is no difference to speak of. */
export function against(relative: number): string {
  const size = Math.abs(relative).toFixed(1)
  return size === "0.0" ? "the same as" : `${size} °C ${relative > 0 ? "hotter" : "cooler"} than`
}

const COVERS: [number[], string, Swatch][] = [
  [[10, 95], "Trees", { label: "Trees", color: [0, 112, 74] }],
  [[20, 30, 40, 90, 100], "Low plants", { label: "Grass, crops and shrubs", color: [179, 207, 74] }],
  [[50], "Built", { label: "Built", color: [179, 68, 127] }],
  [[60, 70], "Bare", { label: "Bare ground", color: [205, 210, 208] }],
  [[80], "Water", { label: "Water", color: [42, 120, 200] }],
]
const CLASSES: Record<number, string> = { 10: "Trees", 20: "Shrubs", 30: "Grass", 40: "Crops", 50: "Buildings, roads and other built surfaces", 60: "Bare ground", 70: "Snow and ice", 80: "Water", 90: "Wetland", 95: "Mangroves", 100: "Moss and lichen" } // prettier-ignore
/** The names of the shares in each cell. */
export const COVER: Record<string, string> = { trees: "Trees", grass: "Grass and shrubs", crops: "Crops", built: "Built", bare: "Bare ground", water: "Water" }

const PRIORITIES: Swatch[] = [
  { label: "All three", color: [80, 17, 59] },
  { label: "Two", color: [161, 70, 122] },
  { label: "One", color: [223, 170, 199] },
  { label: "None", color: [221, 227, 227] },
]

export const LAYERS = {
  surface_temperature_c: {
    title: "Surface temperature",
    group: "Heat",
    unit: "°C, of roofs, roads, fields and treetops seen from above",
    from: "pixels",
    ramp: HEAT_RAMP,
    beyond: "both",
    read: (v) => `${v.toFixed(1)} °C at the surface`,
    not: "This is not the air's temperature or how hot it feels. At night the pattern is different.",
  },
  change_c: {
    title: "Change",
    group: "Heat",
    unit: "°C, of the surface against the area's typical land",
    from: "cells",
    ramp: CHANGE,
    stops: [-4, -2, 0, 2, 4],
    beyond: "both",
    swatches: [{ label: "No clear change", color: UNCLEAR }],
    read: (v, cell) => (cell?.change_clear ? `${Math.abs(v).toFixed(1)} °C ${v > 0 ? "hotter" : "cooler"} than before, against typical land` : "No clear change"),
    not: "Each period is compared with its own typical land. If the whole area warmed alike, this map doesn't show it.",
  },
  priority: {
    title: "Where to look first",
    group: "People",
    unit: "of three: hottest quarter, most people, least green",
    from: "cells",
    swatches: PRIORITIES,
    read: (v) => (v === 0 ? "In none of the three" : `In ${v} of the three`),
    not: "A first screening by surface heat, residents and plants. It knows nothing about age, health, income or work outdoors.",
  },
  people_per_km2: {
    title: "People",
    group: "People",
    unit: "residents per km²",
    from: "cells",
    ramp: TEALS,
    stops: [0, 300, 3000, 10_000, 30_000],
    beyond: "above",
    read: (v) => `${whole.format(v)} residents per km²`,
    not: "Modelled from a census and buildings seen by satellite. Nobody was counted here.",
  },
  picture: {
    title: "Satellite picture",
    group: "Land",
    unit: "true colour, brightened",
    from: "photo",
    read: () => "",
    not: "The middle value of each pixel over the clear mornings, so no single day looked like this.",
  },
  land_cover: {
    title: "Land cover",
    group: "Land",
    unit: "main cover of each 10 m square",
    from: "pixels",
    swatches: COVERS.map(([, , swatch]) => swatch),
    read: (v) => CLASSES[v] ?? "Unknown",
    not: "Made by computer from satellite images. It is right for about 77% of places worldwide.",
  },
  ndvi: {
    title: "Vegetation (NDVI)",
    group: "Land",
    unit: "index, higher is greener",
    from: "pixels",
    ramp: GREEN,
    stops: [0, 0.15, 0.3, 0.45, 0.6],
    beyond: "both",
    read: (v) => `NDVI ${v.toFixed(2)}`,
    not: "Grass, crops and trees can score the same. In dry months fields look bare.",
  },
  ndbi: {
    title: "Built-up index (NDBI)",
    group: "Land",
    unit: "index, higher is more built or more bare",
    from: "pixels",
    ramp: SLATE,
    stops: [-0.2, -0.1, 0, 0.1, 0.2],
    beyond: "both",
    read: (v) => `NDBI ${v.toFixed(2)}`,
    not: "Dry bare soil scores as high as buildings. Compare it with land cover.",
  },
  built: {
    title: "Built-up density",
    group: "Land",
    unit: "% of the ground under buildings, roads and other built surfaces",
    from: "cells",
    ramp: SLATE,
    stops: [0, 25, 50, 75, 100],
    read: (v) => `${percent(v)} built`,
    not: "The share of the ground, not the height of buildings.",
  },
  trees: {
    title: "Tree cover",
    group: "Land",
    unit: "% of the ground under trees",
    from: "cells",
    ramp: GREEN,
    stops: [0, 10, 25, 50, 100],
    read: (v) => `${percent(v)} under trees`,
    not: "Single street trees are often too small to be seen at 10 m.",
  },
} satisfies Record<string, Layer>
export type LayerName = keyof typeof LAYERS
export const layerOf = (name: LayerName): Layer => LAYERS[name]

/** Four even steps, in half degrees, from about the lowest to about the highest. */
function steps(lowest: number, highest: number): number[] {
  const first = Math.round(lowest)
  const step = Math.max(0.5, Math.ceil(((highest - first) / 4) * 2) / 2)
  return [0, 1, 2, 3, 4].map((n) => first + n * step)
}

/** The colours of a layer. Surface temperatures run between the coolest and the hottest twentieth of the area's land. */
export function scaleOf(name: LayerName, summary: Summary): Scale | null {
  const { ramp, stops } = layerOf(name)
  if (!ramp) return null
  const { typical_land_c: typical, coolest_5_c: low, hottest_5_c: high } = summary
  return { ramp, stops: stops ?? steps(typical + low, typical + high), over: false }
}

export const css = (color: readonly number[]) => `rgb(${color.join(" ")})`

/** When a layer's data is from, if not from the study's own mornings. */
export const WHEN: Partial<Record<LayerName, string>> = { land_cover: "2021", built: "2021", trees: "2021", people_per_km2: "Published in 2022" }

/** What colour a value has, or null where nothing is known. */
export function colorOf(name: LayerName, value: number, scale: Scale | null): readonly number[] | null {
  if (!Number.isFinite(value)) return null
  if (name === "land_cover") return COVERS.find(([classes]) => classes.includes(value))?.[2].color ?? null
  if (name === "priority") return PRIORITIES[3 - value]!.color
  return colorAt(scale!.ramp, along(scale!.stops, value))
}

export function cellColor(name: LayerName, cell: Cell, summary: Summary): string | null {
  const value = cell[name as keyof Cell] as number | null | undefined
  if (value === null || value === undefined) return null
  return css(name === "change_c" && !cell.change_clear ? UNCLEAR : colorOf(name, value, scaleOf(name, summary))!)
}

const KM = 111.32 // one degree of latitude, as in the API
const cosine = (latitude: number) => Math.cos((latitude * Math.PI) / 180)
/** Rounded down to a metre or so, so that a side of 40 km is never a little over. */
export function boxAround([lon, lat]: Point, width_km: number, height_km: number): Box {
  const fine = (n: number) => Number(n.toFixed(5))
  const half = (km: number) => Math.floor((km / 2) * 1e5) / 1e5
  const [x, y] = [fine(lon), fine(lat)]
  const [dx, dy] = [half(width_km / (KM * cosine(y))), half(height_km / KM)]
  return [fine(x - dx), fine(y - dy), fine(x + dx), fine(y + dy)]
}
export function sizeOf([west, south, east, north]: Box) {
  const middle = (south + north) / 2
  return { center: [(west + east) / 2, middle] as Point, width_km: (east - west) * KM * cosine(middle), height_km: (north - south) * KM }
}

/** The last three years whose months are over, and the same three ten years before. Years name the season's first month. */
export function usualYears(now: Date, [from, to]: Years): { years: Years; earlier: Years } {
  const over = now.getUTCMonth() + 1 > to
  const last = now.getUTCFullYear() - (over ? 0 : 1) - (from > to ? 1 : 0)
  return { years: [last - 2, last], earlier: [Math.max(FIRST_YEAR, last - 12), last - 10] }
}
export const FIRST_YEAR = 2013

/** The cell a point is in. Cells are squares side by side, so it is the one whose middle is nearest. */
export function cellAt({ features }: CellFile, [lon, lat]: Point, cell_m: number) {
  const reach = (cell_m / 2000) * 1.45 // to the corners, in km
  let [best, nearest] = [null as CellFile["features"][0] | null, reach]
  for (const feature of features) {
    const { lon: x, lat: y } = feature.properties
    const away = Math.hypot((x - lon) * KM * cosine(lat), (y - lat) * KM)
    if (away < nearest) [best, nearest] = [feature, away]
  }
  return best
}

const mercator = (latitude: number) => Math.log(Math.tan(Math.PI / 4 + (latitude * Math.PI) / 360))
/** Which pixel of a picture a point is in, or -1. The picture is laid out like the web map. */
export function pixelAt({ bounds: [west, south, east, north], width, height }: View, [lon, lat]: Point): number {
  const column = Math.floor(((lon - west) / (east - west)) * width)
  const row = Math.floor(((mercator(north) - mercator(lat)) / (mercator(north) - mercator(south))) * height)
  return column < 0 || column >= width || row < 0 || row >= height ? -1 : row * width + column
}

export const monthName = (n: number) => new Date(Date.UTC(2025, n - 1)).toLocaleDateString("en-GB", { month: "long", timeZone: "UTC" })
export const yearsName = ([first, last]: Years) => (first === last ? String(first) : `${first} to ${last}`)
export const monthsAndYears = ([from, to]: Years, years: Years) =>
  `${from === to ? monthName(from) : `${monthName(from)} to ${monthName(to)}`}${years[0] === years[1] ? " " : ", "}${yearsName(years)}`
