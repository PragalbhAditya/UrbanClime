/** Simulation results drawn on surfaces. The files are written by services/api/worker/engines. */

export type Grid = {
  id: string; kind: string; object_id: string | null; name: string
  origin: number[]; u: number[]; v: number[]
  cell_u: number; cell_v: number; nu: number; nv: number
  values: (number | null)[][] // one list per date, row by row; null where there is no surface
} // prettier-ignore

/** One hue from shade to full sun. Amber only ever means the sun. */
export const SUN_RAMP = [[74, 52, 19], [125, 85, 20], [176, 122, 26], [220, 161, 42], [255, 216, 115]] as const // prettier-ignore

export function colorAt(share: number): number[] {
  const at = Math.min(1, Math.max(0, share)) * (SUN_RAMP.length - 1)
  const low = Math.min(Math.floor(at), SUN_RAMP.length - 2)
  return SUN_RAMP[low]!.map((c, i) => Math.round(c + (SUN_RAMP[low + 1]![i]! - c) * (at - low)))
}

/** The top of the scale: the same for every date, so seasons can be compared. */
export const topOf = (grids: Grid[]) =>
  Math.max(1, Math.ceil(grids.reduce((most, g) => g.values.reduce((m, day) => day.reduce<number>((n, v) => Math.max(n, v ?? 0), m), most), 0)))

/** One pixel per cell. Cells without a value stay clear. */
export function paint(grid: Grid, frame: number, top: number): Uint8Array {
  const pixels = new Uint8Array(grid.nu * grid.nv * 4)
  grid.values[frame]!.forEach((value, i) => {
    if (value !== null) pixels.set([...colorAt(value / top), 255], i * 4)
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
export type Result = { grids: Grid[]; frame: number; top: number; opacity: number; unit: string; about: string }

/** How each variable is named, and what it must not be mistaken for. See docs/scientific-methodology/variables.md. */
export const VARIABLES: Record<string, { title: string; unit: string; about: string; not: string }> = {
  direct_sun_hours: {
    title: "Hours of direct sun",
    unit: "hours in the day",
    about: "of direct sun",
    not: "Geometry under a clear sky. It is not daylight, temperature or heat.",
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
