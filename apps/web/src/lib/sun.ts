/** Sun geometry in local solar time (12 is when the sun is highest). Angles in degrees. */

export const DECLINATION = { june: 23.44, equinox: 0, december: -23.44 }

const rad = (degrees: number) => (degrees * Math.PI) / 180
const deg = (radians: number) => (radians * 180) / Math.PI

export function sunPosition(latitude: number, declination: number, hour: number) {
  const [phi, delta, h] = [rad(latitude), rad(declination), rad((hour - 12) * 15)]
  const altitude = Math.asin(Math.sin(phi) * Math.sin(delta) + Math.cos(phi) * Math.cos(delta) * Math.cos(h))
  const azimuth = Math.atan2(
    -Math.cos(delta) * Math.sin(h),
    Math.sin(delta) * Math.cos(phi) - Math.cos(delta) * Math.sin(phi) * Math.cos(h),
  )
  return { altitude: deg(altitude), azimuth: (deg(azimuth) + 360) % 360 }
}

export function sunriseHour(latitude: number, declination: number) {
  return 12 - deg(Math.acos(-Math.tan(rad(latitude)) * Math.tan(rad(declination)))) / 15
}

const norm = (degrees: number) => ((degrees % 360) + 360) % 360

/**
 * Where the sun is at a moment, for live display. NOAA's method, after Meeus; with air refraction near the horizon.
 * Simulations use the engine's own NREL method. sun.test.ts keeps the two within 0.05 degrees.
 */
export function sunAt(when: Date, latitude: number, longitude: number) {
  const days = when.getTime() / 86_400_000 - 10_957.5 // since noon on 1 January 2000
  const t = days / 36_525
  const anomaly = rad(357.52911 + t * (35_999.05029 - 0.0001537 * t))
  const center =
    Math.sin(anomaly) * (1.914602 - t * (0.004817 + 0.000014 * t)) +
    Math.sin(2 * anomaly) * (0.019993 - 0.000101 * t) +
    Math.sin(3 * anomaly) * 0.000289
  const node = rad(125.04 - 1934.136 * t)
  const along = rad(280.46646 + t * (36_000.76983 + 0.0003032 * t) + center - 0.00569 - 0.00478 * Math.sin(node))
  const tilt = rad(23.4392911 - 0.0130042 * t + 0.00256 * Math.cos(node))
  const declination = Math.asin(Math.sin(tilt) * Math.sin(along))
  const ascension = Math.atan2(Math.cos(tilt) * Math.sin(along), Math.cos(along))
  const hour = rad(norm(280.46061837 + 360.98564736629 * days + longitude)) - ascension
  const phi = rad(latitude)
  const true_ = deg(Math.asin(Math.sin(phi) * Math.sin(declination) + Math.cos(phi) * Math.cos(declination) * Math.cos(hour)))
  const azimuth = Math.atan2(
    -Math.cos(declination) * Math.sin(hour),
    Math.sin(declination) * Math.cos(phi) - Math.cos(declination) * Math.sin(phi) * Math.cos(hour),
  )
  return { altitude: true_ + refraction(true_), azimuth: norm(deg(azimuth)) }
}

function refraction(altitude: number) {
  if (altitude > 85) return 0
  const tan = Math.tan(rad(altitude))
  if (altitude > 5) return (58.1 / tan - 0.07 / tan ** 3 + 0.000086 / tan ** 5) / 3600
  if (altitude > -0.575) return (1735 + altitude * (-518.2 + altitude * (103.4 + altitude * (-12.79 + altitude * 0.711)))) / 3600
  return -20.774 / tan / 3600
}

const formatters = new Map<string, Intl.DateTimeFormat>()
function clockIn(zone: string) {
  if (!formatters.has(zone)) {
    formatters.set(zone, new Intl.DateTimeFormat("en-GB", { timeZone: zone, dateStyle: "short", timeStyle: "medium", hourCycle: "h23" }))
  }
  return formatters.get(zone)!
}

/** How far a zone's clocks are ahead of UTC at a moment, in milliseconds. */
export function ahead(when: number, zone: string) {
  const part = Object.fromEntries(clockIn(zone).formatToParts(when).map((p) => [p.type, Number(p.value)]))
  return Date.UTC(part.year!, part.month! - 1, part.day, part.hour, part.minute, part.second) - Math.floor(when / 1000) * 1000
}

/** The moment when clocks in `zone` show this day ("2026-06-21") and this many minutes after midnight. */
export function wallTime(day: string, minutes: number, zone: string): Date {
  const shown = Date.parse(`${day}T00:00:00Z`) + minutes * 60_000
  const guess = shown - ahead(shown, zone)
  return new Date(shown - ahead(guess, zone))
}

export const today = (zone: string) => {
  const part = Object.fromEntries(clockIn(zone).formatToParts(new Date()).map((p) => [p.type, p.value]))
  return `${part.year}-${part.month}-${part.day}`
}

/** Minutes after midnight when the sun comes up and goes down, or null when it doesn't. */
export function sunTimes(day: string, zone: string, latitude: number, longitude: number) {
  let rise: number | null = null
  let set: number | null = null
  const start = wallTime(day, 0, zone).getTime()
  // The top edge of the sun shows when its middle is a quarter of a degree below the horizon.
  const up = (minute: number) => sunAt(new Date(start + minute * 60_000), latitude, longitude).altitude > -0.27
  for (let minute = 1, before = up(0); minute < 1440; minute++) {
    const now = up(minute)
    if (now && !before) rise = minute
    if (!now && before) set = minute
    before = now
  }
  return { rise, set }
}

/** 1123 → "18:43" */
export const clock = (minutes: number) =>
  `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(Math.floor(minutes % 60)).padStart(2, "0")}`
