import { expect, test } from "vitest"
import { polygonsIn } from "@/lib/geojson"
import { area, compass, coordinates, length, parseCoordinates } from "@/lib/units"

test("areas convert to every unit people buy land in", () => {
  expect(area(4046.8564224, "acre")).toBe("1 acre")
  expect(area(10_000, "ha")).toBe("1 ha")
  expect(area(92.90304, "ft2")).toBe("1,000 ft²")
  expect(area(1234.567, "m2")).toBe("1,235 m²")
  expect(area(50, "ha")).toBe("0.005 ha")
})

test("lengths follow the area unit", () => {
  expect(length(30.48, "acre")).toBe("100 ft")
  expect(length(30.48, "ha")).toBe("30.48 m")
})

test("bearings become compass directions", () => {
  expect([0, 44, 91, 225, 359, -90].map(compass)).toEqual(["north", "north-east", "east", "south-west", "north", "west"])
})

test("coordinates are read latitude first and written the same way", () => {
  expect(parseCoordinates("25.617, 85.143")).toEqual([85.143, 25.617])
  expect(parseCoordinates("-33.87 151.2")).toEqual([151.2, -33.87])
  expect(parseCoordinates("Gandhi Maidan")).toBeNull()
  expect(parseCoordinates("585000, 2830000")).toBeNull()
  expect(coordinates([-70.5, -33.4])).toBe("33.40000° S, 70.50000° W")
})

const ring = [[85, 25, 53], [85.001, 25, 53], [85.001, 25.001, 53], [85, 25, 53]]
const flat = ring.map(([x, y]) => [x, y])

test("polygons are found wherever GeoJSON allows them", () => {
  const file = {
    type: "FeatureCollection",
    features: [
      { type: "Feature", properties: { name: "Plot 7" }, geometry: { type: "Polygon", coordinates: [ring] } },
      { type: "Feature", properties: null, geometry: { type: "MultiPolygon", coordinates: [[ring], [ring]] } },
      { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [85, 25] } },
      { type: "Feature", properties: {}, geometry: null },
    ],
  }
  const found = polygonsIn(JSON.stringify(file))
  expect(found.map((f) => f.name)).toEqual(["Plot 7", "Shape 2", "Shape 3"])
  expect(found[0]?.polygon).toEqual({ type: "Polygon", coordinates: [flat] })
})

test.each([
  ["not json", "isn't valid GeoJSON"],
  ['{"type":"Point","coordinates":[85,25]}', "no polygon"],
  ['{"type":"MultiPolygon","coordinates":7}', "isn't valid GeoJSON"],
  ['{"type":"Polygon","coordinates":[],"crs":{"properties":{"name":"urn:ogc:def:crs:EPSG::32645"}}}', "another coordinate system"],
])("a file we can't use explains why: %s", (text, reason) => {
  expect(() => polygonsIn(text)).toThrow(reason)
})
