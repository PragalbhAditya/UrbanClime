import { type CanvasSourceSpecification, type GeoJSONSource, Map as MapLibre, Marker, NavigationControl, ScaleControl } from "maplibre-gl"
import { useEffect, useEffectEvent, useRef, useState } from "react"
import { STREETS, TEAL } from "@/features/gis/base"
import type { Polygon } from "@/lib/geojson"
import type { Box, CellFile, Point } from "./city"

type Props = {
  box: Box // what to show
  outlined?: boolean // draw the box itself
  overlay?: { canvas: HTMLCanvasElement; bounds: Box } | null
  cells?: { type: "FeatureCollection"; features: { type: "Feature"; geometry: Polygon; properties: { color: string } }[] } | null
  strength?: number
  chosen?: CellFile["features"][0]["geometry"] | null
  plot?: Polygon | null
  pins?: { name: string; at: Point }[]
  onPoint?: (at: Point | null) => void
  onPick?: (at: Point) => void
}
const NOTHING = { type: "FeatureCollection" as const, features: [] }
const outline = ([w, s, e, n]: Box) => ({ type: "Polygon" as const, coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] })

/** A street map with one layer of a study under its names and labels. */
export default function CityMap({ box, outlined, overlay, cells, strength = 0.8, chosen, plot, pins = [], onPoint, onPick }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<MapLibre | null>(null)
  const point = useEffectEvent((at: Point | null) => onPoint?.(at))
  const pick = useEffectEvent((at: Point) => onPick?.(at))
  const first = useEffectEvent(() => box)

  useEffect(() => {
    const made = new MapLibre({ container: container.current!, style: STREETS, attributionControl: { compact: true }, bounds: first(), fitBoundsOptions: { padding: 20 } })
    made.addControl(new NavigationControl({ showCompass: false }), "top-right")
    made.addControl(new ScaleControl({ maxWidth: 100 }), "bottom-right")
    made.dragRotate.disable()
    made.touchZoomRotate.disableRotation()
    made.once("style.load", () => {
      made.addSource("cells", { type: "geojson", data: NOTHING })
      made.addSource("lines", { type: "geojson", data: NOTHING })
      made.addLayer({ id: "cells", type: "fill", source: "cells", paint: { "fill-color": ["get", "color"], "fill-antialias": false } }, firstLabel(made))
      made.addLayer({ id: "lines", type: "line", source: "lines", paint: { "line-color": ["get", "color"], "line-width": 2.5 } })
      setMap(made)
    })
    made.on("mousemove", ({ lngLat }) => point([lngLat.lng, lngLat.lat]))
    made.on("mouseout", () => point(null))
    made.on("click", ({ lngLat }) => (point([lngLat.lng, lngLat.lat]), pick([lngLat.lng, lngLat.lat])))
    return () => {
      made.remove()
      setMap(null)
    }
  }, [])

  const frame = box.join()
  useEffect(() => {
    map?.fitBounds(frame.split(",").map(Number) as Box, { padding: 20, animate: false })
  }, [map, frame])

  useEffect(() => {
    if (!map || !overlay) return
    const [w, s, e, n] = overlay.bounds
    // Not in the style's own types, though the map knows it.
    const source: CanvasSourceSpecification = { type: "canvas", canvas: overlay.canvas, animate: false, coordinates: [[w, n], [e, n], [e, s], [w, s]] }
    map.addSource("overlay", source as never)
    map.addLayer({ id: "overlay", type: "raster", source: "overlay", paint: { "raster-resampling": "nearest", "raster-fade-duration": 0 } }, "cells")
    return () => {
      if (!map.getLayer("overlay")) return // the map itself is already gone
      map.removeLayer("overlay")
      map.removeSource("overlay")
    }
  }, [map, overlay])

  useEffect(() => {
    map?.getSource<GeoJSONSource>("cells")?.setData(cells ?? NOTHING)
  }, [map, cells])

  useEffect(() => {
    if (!map) return
    map.setPaintProperty("cells", "fill-opacity", strength)
    if (overlay) map.setPaintProperty("overlay", "raster-opacity", strength)
  }, [map, overlay, strength])

  const drawn = JSON.stringify([
    ...(outlined ? [[outline(box), TEAL]] : []),
    ...(plot ? [[plot, TEAL]] : []),
    ...(chosen ? [[chosen, "#17262b"]] : []),
  ])
  useEffect(() => {
    const features = (JSON.parse(drawn) as [Polygon, string][]).map(([geometry, color]) => ({ type: "Feature" as const, geometry, properties: { color } }))
    map?.getSource<GeoJSONSource>("lines")?.setData({ type: "FeatureCollection", features })
  }, [map, drawn])

  const placed = JSON.stringify(pins)
  useEffect(() => {
    if (!map) return
    const markers = (JSON.parse(placed) as NonNullable<Props["pins"]>).map(({ name, at }) => {
      const element = document.createElement("div")
      element.title = name
      element.className = "bg-primary size-3.5 rounded-full border-2 border-white shadow"
      const marker = new Marker({ element }).setLngLat(at).addTo(map)
      element.setAttribute("role", "img")
      element.setAttribute("aria-label", name)
      return marker
    })
    return () => markers.forEach((marker) => marker.remove())
  }, [map, placed])

  useEffect(() => {
    if (map) map.getCanvas().style.cursor = "crosshair"
  }, [map])

  return <div ref={container} className="size-full" data-testid="city-map" data-ready={map !== null} data-drawn={overlay ? "picture" : cells ? "cells" : ""} />
}

/** Colours go under the names of places, so that people can find their way. */
const firstLabel = (map: MapLibre) => map.getStyle().layers.find((layer) => layer.type === "symbol")?.id
