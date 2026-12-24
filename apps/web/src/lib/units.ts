export type AreaUnit = "m2" | "ha" | "ft2" | "acre"

const FOOT = 0.3048
export const AREA_UNITS: Record<AreaUnit, { label: string; symbol: string; m2: number; feet: boolean }> = {
  m2: { label: "Square metres", symbol: "m²", m2: 1, feet: false },
  ha: { label: "Hectares", symbol: "ha", m2: 10_000, feet: false },
  ft2: { label: "Square feet", symbol: "ft²", m2: FOOT ** 2, feet: true },
  acre: { label: "Acres", symbol: "acres", m2: 4046.8564224, feet: true },
}

const UNIT_KEY = "area-unit"

/** The unit this person chose last, remembered in their browser. */
export function areaUnit(): AreaUnit {
  const saved = localStorage.getItem(UNIT_KEY)
  return saved && saved in AREA_UNITS ? (saved as AreaUnit) : "m2"
}
export const rememberAreaUnit = (unit: AreaUnit) => localStorage.setItem(UNIT_KEY, unit)

const digits = (value: number) => (value >= 1000 ? 0 : value >= 100 ? 1 : value >= 1 ? 2 : 4)
const show = (value: number) =>
  new Intl.NumberFormat("en", { maximumFractionDigits: digits(Math.abs(value)) }).format(value)

export function area(m2: number, unit: AreaUnit): string {
  const amount = show(m2 / AREA_UNITS[unit].m2)
  return `${amount} ${unit === "acre" && amount === "1" ? "acre" : AREA_UNITS[unit].symbol}`
}

/** Lengths follow the chosen area unit: feet with square feet and acres, metres otherwise. */
export const length = (metres: number, unit: AreaUnit) =>
  AREA_UNITS[unit].feet ? `${show(metres / FOOT)} ft` : `${show(metres)} m`

const POINTS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
export const compass = (degrees: number) => POINTS[Math.round((((degrees % 360) + 360) % 360) / 45) % 8]!

export const coordinates = ([longitude, latitude]: [number, number]) =>
  `${Math.abs(latitude).toFixed(5)}° ${latitude < 0 ? "S" : "N"}, ${Math.abs(longitude).toFixed(5)}° ${longitude < 0 ? "W" : "E"}`

/** Reads "25.617, 85.143": latitude first, the way maps and phones write it. */
export function parseCoordinates(text: string): [number, number] | null {
  const match = /^\s*(-?\d+(?:\.\d+)?)\s*°?\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*°?\s*$/.exec(text)
  if (!match) return null
  const [latitude, longitude] = [Number(match[1]), Number(match[2])]
  return Math.abs(latitude) <= 85 && Math.abs(longitude) <= 180 ? [longitude, latitude] : null
}
