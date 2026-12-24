import { expect, test } from "vitest"
import { bytes } from "@/lib/format"
import { DECLINATION, sunPosition } from "@/lib/sun"

test.each([
  [0, "0 B"],
  [1023, "1,023 B"],
  [1024, "1 KB"],
  [1_572_864, "1.5 MB"],
  [5 * 1024 ** 3, "5 GB"],
])("%d bytes reads as %s", (size, text) => expect(bytes(size)).toBe(text))

const PATNA = 25.61

test("noon altitude is 90° minus latitude plus declination", () => {
  expect(sunPosition(PATNA, DECLINATION.equinox, 12).altitude).toBeCloseTo(64.39, 2)
  expect(sunPosition(PATNA, DECLINATION.june, 12).altitude).toBeCloseTo(87.83, 2)
  expect(sunPosition(PATNA, DECLINATION.december, 12).altitude).toBeCloseTo(40.95, 2)
})

test("the equinox sun rises due east at 6 and sets due west at 18", () => {
  const rise = sunPosition(PATNA, DECLINATION.equinox, 6)
  const set = sunPosition(PATNA, DECLINATION.equinox, 18)
  expect(rise.altitude).toBeCloseTo(0, 6)
  expect(rise.azimuth).toBeCloseTo(90, 6)
  expect(set.azimuth).toBeCloseTo(270, 6)
  expect(sunPosition(PATNA, DECLINATION.equinox, 12).azimuth).toBeCloseTo(180, 6)
})
