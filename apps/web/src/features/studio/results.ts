/** Simulation results drawn on surfaces. The files are written by services/api/worker/engines. */

export type Grid = {
  id: string; kind: string; object_id: string | null; name: string
  origin: number[]; u: number[]; v: number[]
  cell_u: number; cell_v: number; nu: number; nv: number
  values: (number | null)[][] // one list per date, row by row; null where there is no surface
} // prettier-ignore

type Ramp = readonly (readonly [number, number, number])[]
/** One hue from shade to full sun. Amber only ever means the sun. */
export const SUN_RAMP: Ramp = [[74, 52, 19], [125, 85, 20], [176, 122, 26], [220, 161, 42], [255, 216, 115]]
/** One hue from dark to bright, for daylight of any kind. */
export const LIGHT_RAMP: Ramp = [[23, 37, 74], [44, 76, 132], [84, 122, 178], [143, 173, 211], [222, 233, 245]]

/** Colours run evenly from one stop to the next, so limits that matter get room on the scale. */
export type Scale = { ramp: Ramp; stops: number[]; over: boolean } // over: some values are above the last stop

export function colorAt(ramp: Ramp, share: number): number[] {
  const at = Math.min(1, Math.max(0, share)) * (ramp.length - 1)
  const low = Math.min(Math.floor(at), ramp.length - 2)
  return ramp[low]!.map((c, i) => Math.round(c + (ramp[low + 1]![i]! - c) * (at - low)))
}

/** How far along the scale a value is, from 0 to 1. */
export function along(stops: number[], value: number): number {
  const next = stops.findIndex((stop) => value < stop)
  if (next === -1) return 1
  if (next === 0) return 0
  return (next - 1 + (value - stops[next - 1]!) / (stops[next]! - stops[next - 1]!)) / (stops.length - 1)
}

const highest = (grids: Grid[]) => grids.reduce((most, g) => g.values.reduce((m, frame) => frame.reduce<number>((n, v) => Math.max(n, v ?? 0), m), most), 0)

/** One scale for every date and version of a result, so they can be compared. */
export function scaleFor(variable: string, grids: Grid[]): Scale {
  const { ramp, stops } = VARIABLES[variable]!
  const most = highest(grids)
  if (stops) return { ramp, stops, over: most > stops.at(-1)! }
  const top = Math.max(1, Math.ceil(most))
  return { ramp, stops: [0, top / 2, top], over: false }
}

/** One pixel per cell. Cells without a value stay clear. */
export function paint(grid: Grid, frame: number, scale: Scale): Uint8Array {
  const pixels = new Uint8Array(grid.nu * grid.nv * 4)
  grid.values[frame]!.forEach((value, i) => {
    if (value !== null) pixels.set([...colorAt(scale.ramp, along(scale.stops, value)), 255], i * 4)
  })
  return pixels
}

/** The value where the pointer is, given as shares of the way along u and v. */
export function valueAt(grid: Grid, frame: number, u: number, v: number): number | null {
  const i = Math.min(grid.nu - 1, Math.floor(u * grid.nu))
  const j = Math.min(grid.nv - 1, Math.floor(v * grid.nv))
  return grid.values[frame]![j * grid.nu + i] ?? null
}

export type SurfaceFile = { variable: string; unit: string; period: string; frames: string[]; surfaces: Grid[] }

/** What the 3D view needs to draw a result. */
export type Result = { grids: Grid[]; frame: number; scale: Scale; opacity: number; read: (value: number) => string }

const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 })
type Variable = { title: string; unit: string; ramp: Ramp; stops?: number[]; read: (value: number) => string; not: string }

/** How each variable is named, and what it must not be mistaken for. See docs/scientific-methodology/variables.md. */
export const VARIABLES: Record<string, Variable> = {
  direct_sun_hours: {
    title: "Hours of direct sun",
    unit: "hours in the day",
    ramp: SUN_RAMP,
    read: (v) => `${v.toFixed(1)} h of direct sun`,
    not: "Geometry under a clear sky. It is not daylight, temperature or heat.",
  },
  daylight_illuminance: {
    title: "Daylight",
    unit: "lux",
    ramp: LIGHT_RAMP,
    stops: [0, 100, 300, 1000, 3000],
    read: (v) => `${whole.format(v)} lux of daylight`,
    not: "Light at one moment, under a standard sky. It is not a measurement, and it says nothing about heat.",
  },
  daylight_autonomy: {
    title: "Enough daylight to work by",
    unit: "% of working hours with 300 lux or more",
    ramp: LIGHT_RAMP,
    stops: [0, 25, 50, 75, 100],
    read: (v) => `${whole.format(v)}% of working hours with 300 lux or more`,
    not: "Known as daylight autonomy. Blinds stay open, and more isn't always better: see the direct sun map too.",
  },
  useful_daylight: {
    title: "Useful daylight",
    unit: "% of working hours from 300 to 3,000 lux",
    ramp: LIGHT_RAMP,
    stops: [0, 25, 50, 75, 100],
    read: (v) => `${whole.format(v)}% of working hours from 300 to 3,000 lux`,
    not: "Hours that are too dark or too bright are both left out.",
  },
  sunlight_hours: {
    title: "Strong direct sun indoors",
    unit: "working hours a year above 1,000 lux from the sun",
    ramp: SUN_RAMP,
    stops: [0, 125, 250, 500, 1000],
    read: (v) => `${whole.format(v)} working hours a year of strong direct sun`,
    not: "More than 250 hours usually means glare and overheating. It is light, not temperature.",
  },
}

export const VALIDATION: Record<string, string> = {
  unvalidated: "Not checked against a reference",
  benchmarked: "Method checked against reference cases, not against measurements here",
  field_validated: "Checked against measurements on site",
}

const days = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" })
/** "2026-06-21" → "21 Jun 2026". Anything else stays as it is. */
export const frameName = (label: string) => (/^\d{4}-\d\d-\d\d$/.test(label) ? days.format(new Date(label)) : label)
