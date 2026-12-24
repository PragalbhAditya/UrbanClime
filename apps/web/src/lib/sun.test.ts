import { expect, test } from "vitest"
import reference from "../../../../services/api/tests/data/sun.json"
import { clock, sunAt, sunTimes, wallTime } from "@/lib/sun"

test("sun positions agree with the engine's to a twentieth of a degree", () => {
  for (const row of reference) {
    const sun = sunAt(new Date(row.when), row.latitude, row.longitude)
    expect(Math.abs(sun.altitude - row.altitude), `${row.place} ${row.when} altitude`).toBeLessThan(0.05)
    const turn = Math.abs(sun.azimuth - row.azimuth) * Math.cos((row.altitude * Math.PI) / 180)
    expect(Math.min(turn, 360 - turn), `${row.place} ${row.when} azimuth`).toBeLessThan(0.05)
  }
})

test("clock times are read in the site's own time zone, summer time included", () => {
  for (const row of reference) {
    const [hours, minutes] = row.clock.split(":").map(Number)
    expect(wallTime(row.day, hours! * 60 + minutes!, row.zone).toISOString()).toBe(new Date(row.when).toISOString())
  }
})

test("sunrise and sunset in Patna", () => {
  // pvlib's sun_rise_set_transit_spa gives 04:59:16 and 18:43:22.
  const { rise, set } = sunTimes("2026-06-21", "Asia/Kolkata", 25.61, 85.14)
  expect(Math.abs(rise! - (4 * 60 + 59.3))).toBeLessThan(2.5)
  expect(Math.abs(set! - (18 * 60 + 43.4))).toBeLessThan(2.5)
  expect(clock(set!)).toMatch(/^18:4\d$/)
})

test("places with a polar night have no sunrise", () => {
  expect(sunTimes("2026-12-21", "Europe/Oslo", 78.2, 15.6)).toEqual({ rise: null, set: null })
})
