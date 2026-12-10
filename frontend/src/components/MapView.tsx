import L from 'leaflet'
import { useEffect, useRef } from 'react'
import type { Bbox, GridInfo, LatLng } from '../backend/types'
import type { Scale } from '../lib/colors'
import { cellAt, paint } from '../lib/render'

const CARTO_KEY = import.meta.env.VITE_CARTO_KEY as string | undefined
/** Maps shown side by side pan and zoom together. */
const SYNCED = new Set<L.Map>()
let syncing = false

export interface MapViewProps {
  grid: GridInfo
  values: Float32Array | null
  scale: Scale
  opacity: number
  onCellClick?: (cell: number, at: LatLng) => void
  drawing: boolean
  vertices: LatLng[]
  onAddVertex: (p: LatLng) => void
  shape: LatLng[] | null
  outline: LatLng[] | null
  focus: LatLng[] | null
  /** the visible area, after every pan/zoom */
  onView?: (bbox: Bbox) => void
  /** pan and zoom together with the other synced maps */
  sync?: boolean
  children?: React.ReactNode
}

/** Leaflet map with ONE canvas image overlay (one pixel per display cell, pixelated). Values come from arrays
 *  already in memory; changing the hour only repaints the canvas — no network call. */
export function MapView(p: MapViewProps) {
  const host = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const overlay = useRef<L.ImageOverlay | null>(null)
  const canvas = useRef<HTMLCanvasElement>(document.createElement('canvas'))
  const drawLayer = useRef<L.LayerGroup | null>(null)
  const outlineLayer = useRef<L.Polygon | null>(null)
  const cb = useRef(p)
  cb.current = p

  useEffect(() => {
    const m = L.map(host.current!, { zoomControl: true, attributionControl: true, preferCanvas: true })
    const [[s, w], [n, e]] = p.grid.display.bounds
    // The map may be created while hidden (a page module is showing): fit once it first has a size, and keep
    // Leaflet's idea of its size current whenever the panel layout changes.
    let fitted = false
    const fit = () => {
      if (!host.current?.clientWidth) return
      m.invalidateSize()
      if (!fitted) { m.fitBounds([[s, w], [n, e]], { padding: [8, 8] }); fitted = true }
    }
    m.setView([(s + n) / 2, (w + e) / 2], 12)
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(host.current!)
    const attribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    const tiles = CARTO_KEY
      ? L.tileLayer(`https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=${CARTO_KEY}`,
          { attribution: `${attribution} &copy; <a href="https://carto.com/attributions">CARTO</a>`, subdomains: 'abcd', maxZoom: 19, className: 'uc-greyscale' })
      : L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution, maxZoom: 19, className: 'uc-greyscale' })
    tiles.addTo(m)
    overlay.current = L.imageOverlay('data:,', [[s, w], [n, e]], { className: 'uc-heat', interactive: false }).addTo(m)
    drawLayer.current = L.layerGroup().addTo(m)
    m.on('click', ev => {
      const { lat, lng } = ev.latlng
      if (cb.current.drawing) cb.current.onAddVertex([lat, lng])
      else {
        const cell = cellAt(cb.current.grid, lat, lng)
        if (cell >= 0) cb.current.onCellClick?.(cell, [lat, lng])
      }
    })
    const view = () => { const b = m.getBounds(); cb.current.onView?.([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]) }
    m.on('moveend', view)
    m.on('move', () => {
      if (syncing || !SYNCED.has(m)) return
      syncing = true
      SYNCED.forEach(o => { if (o !== m) o.setView(m.getCenter(), m.getZoom(), { animate: false }) })
      syncing = false
    })
    view()
    map.current = m
    return () => { ro.disconnect(); SYNCED.delete(m); m.remove(); map.current = null }
  }, [p.grid])

  useEffect(() => {
    if (!overlay.current) return
    if (!p.values) { overlay.current.setUrl('data:,'); return }
    paint(canvas.current, p.grid, p.values, p.scale)
    overlay.current.setUrl(canvas.current.toDataURL())
  }, [p.values, p.scale, p.grid])

  useEffect(() => { overlay.current?.setOpacity(p.opacity) }, [p.opacity])

  useEffect(() => {
    const m = map.current
    if (!m || !p.sync) return
    const other = [...SYNCED][0]
    if (other) m.setView(other.getCenter(), other.getZoom(), { animate: false })   // a newly shown map joins at the current view
    SYNCED.add(m)
    return () => { SYNCED.delete(m) }
  }, [p.sync])

  useEffect(() => {
    const g = drawLayer.current
    if (!g) return
    g.clearLayers()
    const style = { color: '#5FB7C9', weight: 2.5 }
    if (p.shape && p.shape.length >= 3) L.polygon(p.shape, { ...style, fillOpacity: 0.05, dashArray: '6 4' }).addTo(g)
    if (p.drawing && p.vertices.length) {
      L.polyline(p.vertices, style).addTo(g)
      p.vertices.forEach(v => L.circleMarker(v, { radius: 5, color: '#5FB7C9', fillColor: '#fff', fillOpacity: 1, weight: 2 }).addTo(g))
    }
  }, [p.shape, p.drawing, p.vertices])

  useEffect(() => {
    outlineLayer.current?.remove()
    outlineLayer.current = null
    if (map.current && p.outline) outlineLayer.current = L.polygon(p.outline, { color: '#5FB7C9', weight: 3.5, fill: false }).addTo(map.current)
  }, [p.outline])

  useEffect(() => {
    if (map.current && p.focus && p.focus.length) map.current.flyToBounds(L.latLngBounds(p.focus), { padding: [80, 80], maxZoom: 15, duration: 0.6 })
  }, [p.focus])

  useEffect(() => { host.current?.classList.toggle('uc-drawing', p.drawing) }, [p.drawing])

  return (
    <div className="relative h-full w-full">
      <div ref={host} className="h-full w-full" data-testid="map" aria-label="Heat map of the modelled area" role="application" />
      {p.children}
    </div>
  )
}
