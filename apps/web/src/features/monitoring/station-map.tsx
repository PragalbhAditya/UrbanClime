import { type GeoJSONSource, Map as MapLibre, Marker, NavigationControl } from "maplibre-gl"
import { useEffect, useEffectEvent, useRef, useState } from "react"
import { STREETS, TEAL } from "@/features/gis/base"
import { extent, type Polygon } from "@/lib/geojson"

export type Pin = { id: string; name: string; at: [number, number]; look: string }
type Props = {
  plot: Polygon | null
  pins: Pin[]
  selected?: string
  onSelect?: (id: string) => void
  onPlace?: (at: [number, number]) => void // makes a click choose a place
}

/** A small map of the plot with a button for each station. */
export default function StationMap({ plot, pins, selected, onSelect, onPlace }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<MapLibre | null>(null)
  const place = useEffectEvent((at: [number, number]) => onPlace?.(at))
  const select = useEffectEvent((id: string) => onSelect?.(id))
  const frame = useEffectEvent(() => {
    const places = [...pins.map((p) => p.at), ...(plot?.coordinates[0] ?? [])] as [number, number][]
    return places.length > 0 ? { bounds: extent(places), fitBoundsOptions: { padding: { top: 30, bottom: 60, left: 40, right: 40 }, maxZoom: 18 } } : { center: [82, 23] as [number, number], zoom: 3 }
  })
  const placing = onPlace !== undefined

  useEffect(() => {
    const made = new MapLibre({ container: container.current!, style: STREETS, attributionControl: { compact: true }, ...frame() })
    made.addControl(new NavigationControl({ showCompass: false }), "top-right")
    made.once("style.load", () => {
      made.addSource("plot", { type: "geojson", data: { type: "FeatureCollection", features: [] } })
      made.addLayer({ id: "plot", type: "line", source: "plot", paint: { "line-color": TEAL, "line-width": 2 } })
      setMap(made)
    })
    made.on("click", ({ lngLat }) => place([lngLat.lng, lngLat.lat]))
    return () => {
      made.remove()
      setMap(null)
    }
  }, [])

  useEffect(() => {
    if (map && plot) map.getSource<GeoJSONSource>("plot")?.setData({ type: "Feature", properties: {}, geometry: plot })
  }, [map, plot])

  useEffect(() => {
    if (map) map.getCanvas().style.cursor = placing ? "crosshair" : ""
  }, [map, placing])

  // The list is fetched every few seconds. Only a real change should redraw the pins.
  const drawn = JSON.stringify(pins)
  useEffect(() => {
    if (!map) return
    const markers = (JSON.parse(drawn) as Pin[]).map((pin) => {
      const element = document.createElement("button")
      element.type = "button"
      element.setAttribute("aria-label", pin.name)
      element.title = pin.name
      element.className = `size-4 rounded-full border-2 border-white shadow ${pin.look} ${pin.id === selected ? "outline-2 outline-foreground" : ""}`
      element.addEventListener("click", (event) => (event.stopPropagation(), select(pin.id)))
      return new Marker({ element }).setLngLat(pin.at).addTo(map)
    })
    return () => markers.forEach((marker) => marker.remove())
  }, [map, drawn, selected])

  return <div ref={container} className="size-full" data-testid="station-map" data-ready={map !== null} />
}
