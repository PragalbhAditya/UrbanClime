import type { XY } from "./plan"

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
/** One hue from cool to hot, for temperatures indoors and heat added or taken away. */
export const HEAT_RAMP: Ramp = [[216, 150, 185], [192, 108, 150], [161, 70, 122], [123, 42, 93], [80, 17, 59]]
/** One hue from dry to damp. */
export const DAMP_RAMP: Ramp = [[126, 178, 175], [84, 147, 146], [53, 116, 121], [29, 86, 92], [11, 54, 60]]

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

/** One scale for every date, hour and version of a result, so they can be compared. */
export function scaleFor(variable: string, grids: Grid[]): Scale {
  const { ramp, stops, spread } = VARIABLES[variable]!
  let [lowest, highest] = [Infinity, -Infinity]
  for (const { values } of grids) for (const frame of values) for (const v of frame) if (v !== null) [lowest, highest] = [Math.min(lowest, v), Math.max(highest, v)]
  if (stops) return { ramp, stops, over: highest > stops.at(-1)! }
  if (spread && highest >= lowest) return { ramp, stops: evenStops(lowest, highest), over: false }
  const top = Math.max(1, Math.ceil(highest))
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

/** With "hour" as its period, each frame is one hour of a day, named by when it begins: "2025-06-10T12:30". */
export type SurfaceFile = { variable: string; unit: string; period: string; frames: string[]; surfaces: Grid[] }

export const minuteOf = (start: string) => Number(start.slice(11, 13)) * 60 + Number(start.slice(14, 16))
/** Which of a day's hours a time falls in. */
export const hourIn = (starts: string[], minute: number) => (Math.floor((minute - minuteOf(starts[0]!)) / 60) + starts.length) % starts.length
/** "2025-06-10T12:30" → "10 Jun 2025, 12:30 to 13:30" */
export function spanName(start: string) {
  const [from, to] = [minuteOf(start), (minuteOf(start) + 60) % 1440].map((m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`)
  return `${frameName(start.slice(0, 10))}, ${from} to ${to}`
}

/** One value for each room and hour of a year. The first hour begins at `start`, on the clock on the wall. */
export type RoomFile = {
  variable: string; unit: string; period: string; start: string
  outdoors: number[] // air temperature
  rooms: { id: string; name: string; storey: string; building: string; values: number[] }[]
} // prettier-ignore

const HOUR = 3_600_000
const written = (start: string) => Date.parse(`${start.slice(0, 16)}Z`) // what the clock says, whatever the zone

/** Which hour of the file a date and time fall in. The year of the date doesn't matter: the weather has its own. */
export function hourOf({ start, outdoors: { length } }: RoomFile, day: string, minute: number): number {
  const year = new Date(written(start) + 24 * HOUR).getUTCFullYear()
  const date = day.endsWith("-02-29") ? "02-28" : day.slice(5)
  const hour = Math.floor((Date.parse(`${year}-${date}T00:00Z`) + minute * 60_000 - written(start)) / HOUR)
  return (hour + length) % length
}

/** When an hour of the file begins: a month and day, and minutes after midnight. */
export function startOf({ start }: RoomFile, hour: number): { date: string; minute: number } {
  const at = new Date(written(start) + hour * HOUR)
  return { date: at.toISOString().slice(5, 10), minute: at.getUTCHours() * 60 + at.getUTCMinutes() }
}

/** Five round numbers, evenly spread, that hold everything from the lowest to the highest. */
export function evenStops(lowest: number, highest: number): number[] {
  const neat = (n: number) => Number(n.toPrecision(12)) // 0.1 + 0.2 is not quite 0.3
  for (let ten = 0.1; ; ten *= 10) {
    // How far apart, and what the first must be a multiple of
    for (const [step, multiple] of [[1, 0.5], [1.5, 1.5], [2, 1], [2.5, 2.5], [4, 2], [5, 5], [6, 2]].map((pair) => pair.map((n) => neat(n * ten)))) {
      const first = Math.floor(lowest / multiple!) * multiple!
      if (neat(first + 4 * step!) >= highest) return [0, 1, 2, 3, 4].map((n) => neat(first + n * step!))
    }
  }
}

/** One scale for the whole year, so that hours can be compared. */
export function roomScale({ variable, rooms }: RoomFile): Scale {
  const { ramp, stops } = VARIABLES[variable]!
  if (stops) return { ramp, stops, over: false }
  let [lowest, highest] = [Infinity, -Infinity]
  for (const { values } of rooms) for (const v of values) [lowest, highest] = [Math.min(lowest, v), Math.max(highest, v)]
  return { ramp, stops: evenStops(lowest, highest), over: false }
}

/** The corners of a result's surface, seen from above. */
export function outline({ origin, u, v, cell_u, cell_v, nu, nv }: Grid): XY[] {
  const at = (axis: 0 | 1, a: number, b: number) => origin[axis]! + u[axis]! * a + v[axis]! * b
  return [0, nu * cell_u].flatMap((a) => [0, nv * cell_v].map((b): XY => [at(0, a, b), at(1, a, b)]))
}

/** What the 3D view needs to draw a result. Rooms are coloured evenly: there is one value for each. */
export type Result = {
  grids: Grid[]; frame: number; rooms: { id: string; name: string; value: number }[]
  scale: Scale; opacity: number; read: (value: number) => string
} // prettier-ignore

const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 })
type Variable = {
  title: string; unit: string; ramp: Ramp; read: (value: number) => string; not: string
  stops?: number[]
  spread?: boolean // the scale starts near the lowest value instead of at zero
} // prettier-ignore

/** The names of UTCI's own steps. */
export const heatStress = (utci: number) => (utci < 9 ? "Cold stress" : utci < 26 ? "No heat stress" : utci < 32 ? "Moderate heat stress" : utci < 38 ? "Strong heat stress" : utci < 46 ? "Very strong heat stress" : "Extreme heat stress")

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
  operative_temperature: {
    title: "Operative temperature",
    unit: "°C, one value for each room",
    ramp: HEAT_RAMP,
    read: (v) => `${v.toFixed(1)} °C`,
    not: "The average of the air and the surfaces around you, which is close to what people feel. It doesn't show warm and cool spots within a room.",
  },
  zone_air_temperature: {
    title: "Air temperature in rooms",
    unit: "°C, one value for each room",
    ramp: HEAT_RAMP,
    read: (v) => `${v.toFixed(1)} °C`,
    not: "What a shaded thermometer would show. It leaves out warmth from sunny or hot surfaces, and doesn't show differences within a room.",
  },
  zone_radiant_temperature: {
    title: "Radiant temperature in rooms",
    unit: "°C, one value for each room",
    ramp: HEAT_RAMP,
    read: (v) => `${v.toFixed(1)} °C`,
    not: "The average temperature of the surfaces around you. It is neither the air's temperature nor any one surface's.",
  },
  relative_humidity: {
    title: "Relative humidity in rooms",
    unit: "%, one value for each room",
    ramp: DAMP_RAMP,
    stops: [0, 25, 50, 75, 100],
    read: (v) => `${whole.format(v)}%`,
    not: "From the weather, people and cooling. Moisture from cooking, washing and walls is left out.",
  },
  cooling_load: {
    title: "Heat removed by cooling",
    unit: "W, for the whole room",
    ramp: HEAT_RAMP,
    read: (v) => `${whole.format(v)} W`,
    not: "Heat taken out to hold the room's setting. It is not electricity, which is less.",
  },
  heating_load: {
    title: "Heat added by heating",
    unit: "W, for the whole room",
    ramp: HEAT_RAMP,
    read: (v) => `${whole.format(v)} W`,
    not: "Heat put in to hold the room's setting. It is not electricity.",
  },
  solar_gain: {
    title: "Sun's heat through windows",
    unit: "W, for the whole room",
    ramp: SUN_RAMP,
    read: (v) => `${whole.format(v)} W`,
    not: "Sunlight that comes through the glass. Heat that comes through walls and roofs is not in it.",
  },
  internal_gain: {
    title: "Heat from people, lights and equipment",
    unit: "W, for the whole room",
    ramp: HEAT_RAMP,
    read: (v) => `${whole.format(v)} W`,
    not: "From the numbers in each room's properties and the hours of use.",
  },
  utci: {
    title: "How hot it feels",
    unit: "°C, Universal Thermal Climate Index (UTCI)",
    ramp: HEAT_RAMP,
    spread: true,
    read: (v) => `Feels like ${v.toFixed(1)} °C (UTCI), ${heatStress(v).toLowerCase()}`,
    not: "Combines air, sun, warmth from surfaces, humidity and wind for someone walking. It is not the air temperature or how hot the ground is.",
  },
  mean_radiant_temperature: {
    title: "Mean radiant temperature",
    unit: "°C, for someone standing",
    ramp: HEAT_RAMP,
    spread: true,
    read: (v) => `${v.toFixed(1)} °C mean radiant temperature`,
    not: "Sun and warmth from every direction, as one number. It is often far above the air temperature, and is not the temperature of the ground.",
  },
  shade: {
    title: "Shade",
    unit: "% of direct sun kept off, in the middle of the hour",
    ramp: [...SUN_RAMP].reverse(),
    stops: [0, 25, 50, 75, 100],
    read: (v) => `${whole.format(v)}% shade`,
    not: "Direct sun only. Light from the rest of the sky still reaches shaded ground. After sunset there is nothing to show.",
  },
  global_radiation: {
    title: "Sunlight reaching the ground",
    unit: "W/m²",
    ramp: SUN_RAMP,
    spread: true,
    read: (v) => `${whole.format(v)} W/m² of sunlight`,
    not: "Direct and scattered sunlight together, averaged over the hour. It is not heat felt or a temperature.",
  },
  strong_heat_stress: {
    title: "Hours of strong heat stress",
    unit: "hours in the day at 32 °C UTCI or more",
    ramp: HEAT_RAMP,
    spread: true,
    read: (v) => `${v.toFixed(v % 1 ? 1 : 0)} hours of strong heat stress or worse`,
    not: "Counts hours, not how far above the limit they are. It is about how it feels, not the air temperature.",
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
