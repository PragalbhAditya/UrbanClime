import type { GridInfo } from '../backend/types'
import { lut, type Scale } from './colors'

const LUTS = { temp: lut('temp'), delta: lut('delta'), seq: lut('seq') }

/** Paint cell values into a canvas at display resolution (one pixel per display pixel; pixelated when scaled).
 *  The display index maps pixels to model cells (UTM grid in API mode); null means pixel = cell. */
export function paint(canvas: HTMLCanvasElement, grid: GridInfo, values: ArrayLike<number>, scale: Scale): void {
  const { width, height, index } = grid.display
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')!
  const img = ctx.createImageData(width, height)
  const table = LUTS[scale.kind]
  const span = scale.max - scale.min || 1
  const px = img.data
  for (let p = 0; p < width * height; p++) {
    const cell = index ? index[p] : p
    const v = cell >= 0 ? values[cell] : NaN
    if (!Number.isFinite(v) || (scale.kind === 'delta' && Math.abs(v) < 0.02)) { px[p * 4 + 3] = 0; continue }   // no change: show the base map
    if (scale.cats) {
      const c = scale.cats[Math.round(v)]
      if (c) { px[p * 4] = c.rgb[0]; px[p * 4 + 1] = c.rgb[1]; px[p * 4 + 2] = c.rgb[2]; px[p * 4 + 3] = 255 } else px[p * 4 + 3] = 0
      continue
    }
    const t = Math.round(Math.min(1, Math.max(0, (v - scale.min) / span)) * 255) * 4
    px[p * 4] = table[t]; px[p * 4 + 1] = table[t + 1]; px[p * 4 + 2] = table[t + 2]; px[p * 4 + 3] = 255
  }
  ctx.putImageData(img, 0, 0)
}

/** Cell id under a lat/lng (display raster is linear in Web Mercator). -1 outside. */
export function cellAt(grid: GridInfo, lat: number, lng: number): number {
  const [[s, w], [n, e]] = grid.display.bounds
  const merc = (la: number) => Math.log(Math.tan(Math.PI / 4 + (la * Math.PI) / 360))
  const x = (lng - w) / (e - w)
  const y = (merc(n) - merc(lat)) / (merc(n) - merc(s))
  if (x < 0 || x >= 1 || y < 0 || y >= 1) return -1
  const p = Math.floor(y * grid.display.height) * grid.display.width + Math.floor(x * grid.display.width)
  return grid.display.index ? grid.display.index[p] : p
}
