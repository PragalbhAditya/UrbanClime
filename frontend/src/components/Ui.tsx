import { useEffect, useRef } from 'react'
import type { GridInfo } from '../backend/types'
import type { Provenance as Prov } from '../backend/v2'
import type { Scale } from '../lib/colors'
import { paint } from '../lib/render'
import { Legend } from './Legend'
import { Empty } from './States'

/** Full-width module page: one heading, one plain-language line saying what the page answers. */
export function Page({ title, lede, children, wide = false }: { title: string; lede: string; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={`mx-auto ${wide ? 'max-w-6xl' : 'max-w-5xl'} space-y-5 p-5`}>
      <header>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-(--ink-2)">{lede}</p>
      </header>
      {children}
    </div>
  )
}

export function Section({ title, children, id }: { title: string; children: React.ReactNode; id?: string }) {
  const hid = `s-${id ?? title.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <section aria-labelledby={hid} className="rounded-md border border-(--rule) bg-(--panel) p-4">
      <h2 id={hid} className="font-semibold">{title}</h2>
      <div className="mt-2 text-sm">{children}</div>
    </section>
  )
}

/** Every result says where it came from: run, data source, model version, when it was processed. */
export function Provenance({ p }: { p: Prov | undefined }) {
  if (!p) return null
  return (
    <details className="text-xs text-(--ink-2)" data-testid="provenance">
      <summary className="cursor-pointer">
        Run <span className="font-mono">{p.run_id}</span>, {p.synthetic ? 'synthetic sample data' : 'real data'}, model {p.model.version} ({p.model.git_commit}), processed {p.processed.slice(0, 16).replace('T', ' ')} UTC
      </summary>
      <dl className="mt-1 grid grid-cols-[8rem_1fr] gap-x-3 gap-y-0.5">
        <dt>Area</dt><dd>{p.aoi.name}, {p.aoi.crs}, {p.grid_m} m grid</dd>
        <dt>Resolution</dt><dd>{p.resolution_note}</dd>
        <dt>ML layer</dt><dd>{p.model.ml}</dd>
        <dt>Config hash</dt><dd className="font-mono">{p.model.config_hash}</dd>
        <dt>Sources</dt><dd>{p.sources.map(s => `${s.name}${s.acquired ? ` (${s.acquired})` : ''}`).join('; ')}</dd>
      </dl>
    </details>
  )
}

export function NeedsServer({ what }: { what: string }) {
  return (
    <Empty>
      <p className="font-semibold text-(--ink)">{what} runs on the UrbanClime server.</p>
      <p className="mt-1">This page is the in-browser demo, which carries only the heat atlas, hotspots, the cooling planner and the validation basics.
        Start the server with <code className="rounded bg-(--sunken) px-1">make serve</code> (sample mode works offline) and open the app it serves.</p>
    </Empty>
  )
}

export function Segmented<T extends string>({ name, value, options, onChange, label }: {
  name: string; value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label?: string
}) {
  return (
    <fieldset>
      {label ? <legend className="text-sm font-semibold">{label}</legend> : <legend className="sr-only">{name}</legend>}
      <div className="mt-1 flex flex-wrap gap-1 rounded-md bg-(--sunken) p-1">
        {options.map(([v, text]) => (
          <label key={v} className={`flex-1 cursor-pointer whitespace-nowrap rounded px-2 py-1 text-center text-sm ${value === v ? 'bg-(--panel) font-semibold shadow-sm' : 'text-(--ink-2)'}`}>
            <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} className="sr-only" />{text}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function Table({ columns, rows, testId, onRow, numeric = [] }: {
  columns: string[]; rows: React.ReactNode[][]; testId?: string; onRow?: (i: number) => void; numeric?: number[]
}) {
  return (
    <div className="overflow-x-auto rounded-md border border-(--rule)">
      <table className="w-full text-sm" data-testid={testId}>
        <thead className="bg-(--sunken) text-left text-xs text-(--ink-2)">
          <tr>{columns.map((c, i) => <th key={c} scope="col" className={`p-2 font-medium ${numeric.includes(i) ? 'text-right' : ''}`}>{c}</th>)}</tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map((r, i) => (
            <tr key={i} className={`border-t border-(--rule-2) ${onRow ? 'cursor-pointer hover:bg-(--sunken)' : ''}`} onClick={onRow && (() => onRow(i))}
              tabIndex={onRow ? 0 : undefined} onKeyDown={onRow && (e => { if (e.key === 'Enter') onRow(i) })}>
              {r.map((c, j) => <td key={j} className={`p-2 align-top ${numeric.includes(j) ? 'whitespace-nowrap text-right' : ''}`}>{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A grid layer drawn to a canvas without the slippy map: for pages that compare several maps side by side. */
export function MiniMap({ grid, values, scale, title, error = '' }: { grid: GridInfo; values: Float32Array; scale: Scale; title: string; error?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => { if (ref.current) paint(ref.current, grid, values, scale) }, [grid, values, scale])
  return (
    <figure className="space-y-2">
      <canvas ref={ref} role="img" aria-label={title} className="w-full rounded border border-(--rule) bg-(--sunken)" style={{ imageRendering: 'pixelated' }} />
      <Legend scale={scale} title={title} error={error} compact />
    </figure>
  )
}

/** 24 small bars, one per hour; the selected hour is outlined. */
export function HourBars({ values, hour, unit, label }: { values: number[]; hour: number; unit: string; label: string }) {
  const fin = values.filter(Number.isFinite)
  if (!fin.length) return null
  const lo = Math.min(...fin), hi = Math.max(...fin), span = hi - lo || 1
  return (
    <figure>
      <svg viewBox="0 0 240 64" className="uc-chart w-full" role="img" aria-label={`${label}, by hour, ${lo.toFixed(1)} to ${hi.toFixed(1)} ${unit}`}>
        {values.map((v, h) => {
          const height = Number.isFinite(v) ? 6 + ((v - lo) / span) * 46 : 0
          return <rect key={h} x={h * 10 + 1} y={54 - height} width={8} height={height} rx={1}
            style={{ fill: h === hour ? 'var(--river)' : 'var(--ink-3)' }} />
        })}
        {[0, 6, 12, 18].map(h => <text key={h} x={h * 10 + 5} y={63} fontSize="8" textAnchor="middle">{h}</text>)}
      </svg>
      <figcaption className="text-xs text-(--ink-2)">{label}: {lo.toFixed(1)} to {hi.toFixed(1)} {unit}. Highlighted bar: the selected hour.</figcaption>
    </figure>
  )
}

/** ₹ in crore / lakh; unit thresholds sit just below 1 crore and 1 lakh so rounding never prints "100.0 lakh". */
export const money = (v: number | null | undefined, cur = 'INR') =>
  v == null ? '–' : cur === 'INR' ? (v >= 9.995e6 ? `₹${(v / 1e7).toFixed(2)} crore` : v >= 99_999.5 ? `₹${(v / 1e5).toFixed(1)} lakh` : `₹${Math.round(v).toLocaleString('en-IN')}`)
    : `${Math.round(v).toLocaleString()} ${cur}`

/** What a map module hands the shell: the raster to draw, its scale and legend text. */
export interface Layer { values: Float32Array; scale: Scale; title: string; error: string }
export interface MapModuleProps {
  grid: GridInfo
  date: string
  hour: number
  setHour: (h: number) => void
  onLayer: (l: Layer | null) => void
  /** outline (and optionally fly to) a zone; null clears */
  onZone: (ring: [number, number][] | null, fly?: boolean) => void
  picked: { cell: number; at: [number, number] } | null
}
