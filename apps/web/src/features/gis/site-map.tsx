import "maplibre-gl/dist/maplibre-gl.css"
import {
  type GeoJSONSource,
  type LngLatBoundsLike,
  Map as MapLibre,
  type MapMouseEvent,
  NavigationControl,
  ScaleControl,
  setWorkerUrl,
} from "maplibre-gl"
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url"
import { useEffect, useEffectEvent, useRef, useState } from "react"
import {
  TerraDraw,
  TerraDrawLineStringMode,
  TerraDrawPointMode,
  TerraDrawPolygonMode,
  TerraDrawSelectMode,
  ValidateNotSelfIntersecting,
} from "terra-draw"
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter"
import { extent, type Polygon } from "@/lib/geojson"
import { ALL_KINDS, KINDS, type DrawShape, type Feature, type Kind } from "./kinds"

setWorkerUrl(workerUrl)

const STREETS = "https://tiles.openfreemap.org/styles/positron"
const TERRAIN = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
const TEAL = "#0f5c63"
const NOTHING = { type: "FeatureCollection" as const, features: [] }

export type Tool = { type: "none" | "draw" | "edit" } | { type: "add"; shape: DrawShape }
/** A place to move to. Make a new object to move there again. */
export type View = { center: [number, number]; zoom?: number } | { fit: Polygon }

type Props = {
  plot: Polygon | null
  onPlot: (plot: Polygon) => void
  tool: Tool
  onShape: (geometry: { type: string; coordinates: unknown }) => void
  features: Feature[]
  hidden: ReadonlySet<Kind>
  selected: string | null
  onSelect: (id: string | null) => void
  view: View
  onPointer: (position: [number, number]) => void
  onCenter: (position: [number, number]) => void
  terrain: boolean
  satellite: { tiles: string; attribution: string; visible: boolean } | null
  onTrouble: () => void
}

const boundsOf = (plot: Polygon): LngLatBoundsLike => extent(plot.coordinates[0] ?? [])

function newDraw(map: MapLibre) {
  const line = { outlineColor: TEAL, outlineWidth: 2 } as const
  return new TerraDraw({
    adapter: new TerraDrawMapLibreGLAdapter({ map, coordinatePrecision: 9 }),
    modes: [
      new TerraDrawPolygonMode({
        validation: (feature, { updateType }) =>
          updateType === "finish" || updateType === "commit" ? ValidateNotSelfIntersecting(feature) : { valid: true },
        styles: { fillColor: TEAL, fillOpacity: 0.15, closingPointColor: TEAL, closingPointWidth: 6, ...line },
      }),
      new TerraDrawLineStringMode({ styles: { lineStringColor: TEAL, lineStringWidth: 3 } }),
      new TerraDrawPointMode({ styles: { pointColor: TEAL, pointWidth: 6 } }),
      new TerraDrawSelectMode({
        flags: {
          polygon: {
            feature: {
              draggable: true,
              validation: (feature) => ValidateNotSelfIntersecting(feature),
              coordinates: { draggable: true, midpoints: { draggable: true }, deletable: true },
            },
          },
        },
        allowManualDeselection: false,
        styles: {
          selectedPolygonColor: TEAL,
          selectedPolygonFillOpacity: 0.15,
          selectedPolygonOutlineColor: TEAL,
          selectedPolygonOutlineWidth: 2,
          selectionPointColor: "#ffffff",
          selectionPointOutlineColor: TEAL,
          selectionPointOutlineWidth: 2,
          selectionPointWidth: 6,
          midPointColor: TEAL,
          midPointWidth: 4,
          midPointOutlineWidth: 0,
        },
      }),
    ],
  })
}

function addLayers(map: MapLibre, satellite: Props["satellite"]) {
  if (satellite) {
    map.addSource("satellite", {
      type: "raster",
      tiles: [satellite.tiles],
      tileSize: 256,
      attribution: satellite.attribution,
    })
    map.addLayer({ id: "satellite", type: "raster", source: "satellite", layout: { visibility: "none" } })
  }
  map.addSource("terrain", {
    type: "raster-dem",
    tiles: [TERRAIN],
    encoding: "terrarium",
    tileSize: 256,
    maxzoom: 14,
    attribution: "Terrain: Mapzen, SRTM courtesy of the U.S. Geological Survey",
  })
  map.addLayer({ id: "terrain", type: "hillshade", source: "terrain", layout: { visibility: "none" } })

  const color = [
    "match",
    ["get", "kind"],
    ...ALL_KINDS.flatMap((kind) => [kind, KINDS[kind].color]),
    TEAL,
  ] as unknown as string
  map.addSource("features", { type: "geojson", data: NOTHING, promoteId: "id" })
  const shape = (type: string) => ["==", ["geometry-type"], type] as never
  map.addLayer({
    id: "features-fill",
    type: "fill",
    source: "features",
    filter: shape("Polygon"),
    paint: { "fill-color": color, "fill-opacity": 0.45 },
  })
  map.addLayer({
    id: "features-line",
    type: "line",
    source: "features",
    filter: ["!=", ["geometry-type"], "Point"] as never,
    paint: { "line-color": color, "line-width": ["match", ["get", "kind"], "road", 3, "footpath", 2, 1] },
  })
  map.addLayer({
    id: "features-point",
    type: "circle",
    source: "features",
    filter: shape("Point"),
    paint: { "circle-color": color, "circle-radius": 5, "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 },
  })
  map.addSource("selected", { type: "geojson", data: NOTHING })
  map.addLayer({
    id: "selected-line",
    type: "line",
    source: "selected",
    paint: { "line-color": "#ab3018", "line-width": 4 },
  })
  map.addLayer({
    id: "selected-point",
    type: "circle",
    source: "selected",
    filter: shape("Point"),
    paint: { "circle-radius": 9, "circle-opacity": 0, "circle-stroke-color": "#ab3018", "circle-stroke-width": 3 },
  })
  map.addSource("plot", { type: "geojson", data: NOTHING })
  map.addLayer({ id: "plot-fill", type: "fill", source: "plot", paint: { "fill-color": TEAL, "fill-opacity": 0.12 } })
  map.addLayer({ id: "plot-line", type: "line", source: "plot", paint: { "line-color": TEAL, "line-width": 3 } })
}

const setData = (map: MapLibre, id: string, data: unknown) => map.getSource<GeoJSONSource>(id)?.setData(data as never)
const CLICKABLE = ["features-point", "features-line", "features-fill"]

export default function SiteMap(props: Props) {
  const { plot, tool, features, hidden, selected, view, terrain, satellite } = props
  const container = useRef<HTMLDivElement>(null)
  const drawn = useRef<Polygon | null>(null) // the outline the drawing tool already shows
  const [ready, setReady] = useState<{ map: MapLibre; draw: TerraDraw } | null>(null)

  const pointer = useEffectEvent(props.onPointer)
  const center = useEffectEvent(props.onCenter)
  const trouble = useEffectEvent(props.onTrouble)
  const click = useEffectEvent((event: MapMouseEvent) => {
    if (tool.type !== "none") return
    const { x, y } = event.point
    const hits = event.target.queryRenderedFeatures([[x - 4, y - 4], [x + 4, y + 4]], { layers: CLICKABLE })
    props.onSelect((hits[0]?.properties.id as string | undefined) ?? null)
  })
  const finish = useEffectEvent((draw: TerraDraw, id: string | number) => {
    const geometry = draw.getSnapshotFeature(id)?.geometry
    if (!geometry) return
    if (tool.type === "add") {
      draw.clear()
      props.onShape(geometry)
    } else {
      drawn.current = geometry as Polygon
      props.onPlot(drawn.current)
    }
  })
  const start = useEffectEvent((map: MapLibre) => addLayers(map, satellite))
  const initial = useEffectEvent(() => view)

  useEffect(() => {
    const first = initial()
    const map = new MapLibre({
      container: container.current!,
      style: STREETS,
      attributionControl: { compact: false },
      ...("fit" in first
        ? { bounds: boundsOf(first.fit), fitBoundsOptions: { padding: 80, maxZoom: 19 } }
        : { center: first.center, zoom: first.zoom ?? 12 }),
    })
    map.addControl(new NavigationControl({ visualizePitch: true }), "top-right")
    map.addControl(new ScaleControl({ unit: "metric" }), "bottom-right")
    let draw: TerraDraw | undefined
    map.once("style.load", () => {
      start(map)
      draw = newDraw(map)
      draw.start()
      draw.on("finish", (id) => finish(draw!, id))
      center(map.getCenter().toArray() as [number, number])
      setReady({ map, draw })
    })
    map.on("click", click)
    map.on("mousemove", (event) => pointer(event.lngLat.toArray() as [number, number]))
    map.on("moveend", () => center(map.getCenter().toArray() as [number, number]))
    map.on("error", () => !map.isStyleLoaded() && trouble())
    return () => {
      draw?.stop()
      map.remove()
      setReady(null)
    }
  }, [])

  const seen = useRef(view)
  useEffect(() => {
    if (!ready || seen.current === view) return
    seen.current = view
    if ("fit" in view) ready.map.fitBounds(boundsOf(view.fit), { padding: 80, maxZoom: 19 })
    else ready.map.flyTo({ center: view.center, zoom: view.zoom ?? Math.max(ready.map.getZoom(), 17) })
  }, [ready, view])

  const editing = tool.type === "edit"
  useEffect(() => {
    if (!ready) return
    setData(ready.map, "plot", plot && !editing ? { type: "Feature", properties: {}, geometry: plot } : NOTHING)
  }, [ready, plot, editing])

  useEffect(() => {
    if (!ready || !editing || !plot || drawn.current === plot) return
    drawn.current = plot
    ready.draw.clear()
    const id = ready.draw.getFeatureId()
    ready.draw.addFeatures([{ id, type: "Feature", properties: { mode: "polygon" }, geometry: plot }])
    ready.draw.selectFeature(id)
  }, [ready, plot, editing])

  const shape = tool.type === "add" ? tool.shape : tool.type
  useEffect(() => {
    if (!ready) return
    const { draw, map } = ready
    if (shape === "edit") {
      // Coming straight from drawing: keep the finished outline and let its corners be dragged.
      const last = draw.getSnapshot().find((f) => f.properties.mode === "polygon")
      if (last?.id !== undefined) draw.selectFeature(last.id)
      return
    }
    drawn.current = null
    draw.clear()
    draw.setMode(shape === "none" ? "select" : shape === "draw" ? "polygon" : shape)
    map.getCanvas().style.cursor = shape === "none" ? "" : "crosshair"
  }, [ready, shape])

  useEffect(() => {
    if (!ready) return
    const shown = features.filter((f) => !hidden.has(f.kind))
    const collection = (items: Feature[]) => ({
      type: "FeatureCollection",
      features: items.map((f) => ({ type: "Feature", properties: { id: f.id, kind: f.kind }, geometry: f.geometry })),
    })
    setData(ready.map, "features", collection(shown))
    setData(ready.map, "selected", collection(shown.filter((f) => f.id === selected)))
  }, [ready, features, hidden, selected])

  const imagery = satellite?.visible ?? false
  useEffect(() => {
    if (!ready) return
    ready.map.setLayoutProperty("terrain", "visibility", terrain ? "visible" : "none")
    if (ready.map.getLayer("satellite")) {
      ready.map.setLayoutProperty("satellite", "visibility", imagery ? "visible" : "none")
    }
  }, [ready, terrain, imagery])

  return <div ref={container} className="size-full" data-ready={ready !== null} data-testid="map" />
}
