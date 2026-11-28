import type { GridInfo } from '../backend/types'
import { cssGradient, deltaColor, tempColor, type Scale } from './colors'
import { fileStamp, hourLabel } from './format'
import { paint } from './render'

export interface PngSpec {
  grid: GridInfo
  values: ArrayLike<number>
  scale: Scale
  title: string
  date: string
  hour: number
  scenario: string
  errorNote: string
  night: boolean
}

/** Offscreen PNG: heat raster (no base map, so the canvas is never tainted) + title, legend, date, hour,
 *  scenario, data-source badge and error note. */
export async function mapPng(s: PngSpec): Promise<{ blob: Blob; name: string }> {
  const src = document.createElement('canvas')
  paint(src, s.grid, s.values, s.scale)
  const W = 1200, pad = 32
  const mapW = W - 2 * pad
  const mapH = Math.round((mapW * src.height) / src.width)
  const H = mapH + 250
  const c = document.createElement('canvas')
  c.width = W
  c.height = H
  const g = c.getContext('2d')!
  g.fillStyle = '#F6F7F9'
  g.fillRect(0, 0, W, H)
  g.fillStyle = '#1F2433'
  g.font = '600 26px system-ui, sans-serif'
  g.fillText(s.title, pad, 46)
  g.font = '16px system-ui, sans-serif'
  g.fillStyle = '#3D4456'
  g.fillText(`${s.date}, ${hourLabel(s.hour)} ${s.grid.tz}   Scenario: ${s.scenario}`, pad, 72)
  // data-source badge
  const synthetic = s.grid.dataSource === 'synthetic'
  const badge = synthetic ? 'SYNTHETIC DATA — not real results' : 'Real data'
  g.font = '600 16px system-ui, sans-serif'
  const bw = g.measureText(badge).width + 24
  g.fillStyle = synthetic ? '#FFF1CC' : '#E3F1E6'
  g.fillRect(W - pad - bw, 28, bw, 32)
  g.fillStyle = synthetic ? '#7A4E00' : '#1E5631'
  g.fillText(badge, W - pad - bw + 12, 50)
  g.imageSmoothingEnabled = false
  g.drawImage(src, pad, 92, mapW, mapH)
  g.strokeStyle = '#D5D9E0'
  g.strokeRect(pad, 92, mapW, mapH)
  // legend
  const ly = 92 + mapH + 28
  const lw = 420
  const grad = g.createLinearGradient(pad, 0, pad + lw, 0)
  for (let i = 0; i <= 10; i++) {
    const [r, gg, b] = (s.scale.kind === 'temp' ? tempColor : deltaColor)(i / 10)
    grad.addColorStop(i / 10, `rgb(${r},${gg},${b})`)
  }
  g.fillStyle = grad
  g.fillRect(pad, ly, lw, 18)
  g.fillStyle = '#1F2433'
  g.font = '14px system-ui, sans-serif'
  g.fillText(`${s.scale.min.toFixed(1)} °C`, pad, ly + 38)
  const hi = `${s.scale.max.toFixed(1)} °C`
  g.fillText(hi, pad + lw - g.measureText(hi).width, ly + 38)
  g.fillText(s.scale.kind === 'delta' ? 'Change, scenario − baseline (blue = cooler)' : 'Temperature', pad + lw + 20, ly + 14)
  g.fillStyle = '#3D4456'
  g.fillText(`Error: ${s.errorNote}`, pad, ly + 70)
  if (s.night) g.fillText(`Night hour: modelled, not satellite-observed. Landsat passes about ${s.grid.overpassIst} ${s.grid.tz}.`, pad, ly + 94)
  g.fillText(`Source: ${s.grid.sourceLabel}. Run ${s.grid.runId}. UrbanClime, 100 m grid.`, pad, ly + 118)
  const blob = await new Promise<Blob>((res, rej) => c.toBlob(b => (b ? res(b) : rej(new Error('PNG export failed'))), 'image/png'))
  return { blob, name: `urbanclime_map_${fileStamp(s.date, s.hour, s.scenario, s.grid.dataSource)}.png` }
}

export { cssGradient }
