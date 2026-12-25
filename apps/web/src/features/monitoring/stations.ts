import type { Schemas } from "@/services/api"

export type Station = Schemas["DeviceOut"]
export type Variable = Schemas["LatestOut"]["variable"]

export const VARIABLES: Record<Variable, { title: string; unit: string }> = {
  air_temperature: { title: "Air temperature", unit: "°C" },
  relative_humidity: { title: "Relative humidity", unit: "%" },
  surface_temperature: { title: "Surface temperature", unit: "°C" },
  wind_speed: { title: "Wind speed", unit: "m/s" },
  solar_irradiance: { title: "Sunlight", unit: "W/m²" },
}

export const STATES: Record<Station["state"], { label: string; look: string }> = {
  online: { label: "Online", look: "bg-primary" },
  silent: { label: "Silent", look: "bg-destructive" },
  waiting: { label: "Waiting for its first reading", look: "bg-input" },
  retired: { label: "Retired", look: "bg-input" },
}

/** One decimal at most: these sensors are good to a few tenths. */
export const neat = (value: number) => String(Math.round(value * 10) / 10)

export const every = (seconds: number) => {
  const [n, unit] = seconds % 3600 === 0 ? [seconds / 3600, "hour"] : seconds % 60 === 0 ? [seconds / 60, "minute"] : [seconds, "second"]
  return n === 1 ? `every ${unit}` : `every ${n} ${unit}s`
}
