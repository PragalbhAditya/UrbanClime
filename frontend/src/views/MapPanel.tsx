import { CLASSES, CLASS_LABELS, type GridInfo } from '../backend/types'
import { fmt, hourLabel, isNight, people, prettyDate } from '../lib/format'
import { More, type Layer } from '../components/Ui'
import type { V2 } from '../backend/v2'
import { hviScale } from './HviPanel'

export interface MapPanelProps {
  grid: GridInfo
  variable: 'ts' | 'ta'
  setVariable: (v: 'ts' | 'ta') => void
  hour: number
  setHour: (h: number) => void
  playing: boolean
  setPlaying: (p: boolean) => void
  opacity: number
  setOpacity: (o: number) => void
  cell: number | null
  cellValues: { ts: number; ta: number } | null
  onExportPng: () => void
  exporting: boolean
  context: Context
  setContext: (c: Context) => void
  /** HVI and uncertainty layers come from the server; null in the in-browser demo */
  v2: V2 | null
  contextError: string | null
  cmpDate: string
  setCmpDate: (d: string) => void
  date: string
}

export type Context = '' | 'veg' | 'built' | 'pop' | ServerContext
export type ServerContext = 'hvi' | 'unc'
export const CONTEXT_LABEL: Record<Exclude<Context, ''>, string> = {
  veg: 'Vegetation cover (trees + grass and crops)', built: 'Built cover (roofs + paving)', pop: 'Residents per 100 m cell',
  hvi: 'Heat Vulnerability Index', unc: 'Uncertainty of daytime surface temperature',
}
export const isServerContext = (c: Context): c is ServerContext => c === 'hvi' || c === 'unc'

/** Layers that live on the server: the equal-weight HVI and the per-cell held-out error map. */
export async function serverContextLayer(v2: V2, date: string, c: ServerContext): Promise<Layer> {
  if (c === 'hvi') {
    const d = await v2.hvi(date)
    return { values: d.maps.hvi, ...hviScale('hvi', d), error: 'Equal component weights; change them in Heat Vulnerability.' }
  }
  const u = await v2.uncertainty(date)
  const max = Math.max(1, Math.ceil(Math.max(...Object.values(u.ts_day.by_class_rmse))))
  return { values: u.maps.ts_day_rmse, title: "Uncertainty: held-out RMSE of daytime surface temperature for each cell's dominant cover, °C",
    scale: { kind: 'seq', min: 0, max, note: u.ts_day.note }, error: '' }
}

/** Static context layers from data the browser already holds: land-cover fractions (roof, paved, tree, lowveg, …) and residents. */
export function contextLayer(g: GridInfo, c: Exclude<Context, '' | ServerContext>): Layer {
  const f = g.fractions, v = new Float32Array(g.ny * g.nx)
  for (let i = 0; i < v.length; i++) v[i] = c === 'pop' ? g.population[i] : 100 * (c === 'veg' ? f[2][i] + f[3][i] : f[0][i] + f[1][i])
  const finite = Array.from(v).filter(Number.isFinite).sort((a, b) => a - b)
  const max = c === 'pop' ? Math.max(1, Math.round(finite[Math.floor(finite.length * 0.99)] ?? 1)) : 100   // p99, so a few dense cells don't wash out the rest
  return {
    values: v, title: CONTEXT_LABEL[c], error: '',
    scale: { kind: 'seq', min: 0, max, unit: c === 'pop' ? 'residents' : '%',
      note: c === 'pop' ? 'Modelled residents from gridded population data, not a census count.' : "Share of each cell's area, from the land-cover and building-footprint inputs." },
  }
}

export function HourControls(p: Pick<MapPanelProps, 'hour' | 'setHour' | 'playing' | 'setPlaying' | 'grid'>) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <label htmlFor="hour" className="text-sm font-semibold">Hour of day</label>
        <span className="text-lg font-semibold tabular-nums" aria-live="polite">{hourLabel(p.hour)} {p.grid.tz}</span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <button className="uc-btn w-24 shrink-0 whitespace-nowrap" onClick={() => p.setPlaying(!p.playing)} aria-pressed={p.playing} data-testid="play">
          {p.playing ? 'Pause' : 'Play day'}
        </button>
        <input id="hour" type="range" min={0} max={23} step={1} value={p.hour} className="w-full"
          aria-valuetext={`${hourLabel(p.hour)} ${p.grid.tz}${isNight(p.hour) ? ', night, modelled' : ''}`}
          onChange={e => { p.setPlaying(false); p.setHour(Number(e.target.value)) }} data-testid="hour-slider" />
      </div>
      <div className="mt-0.5 flex justify-between text-xs text-(--ink-2)" aria-hidden><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
    </div>
  )
}

export function VariableToggle({ variable, setVariable }: Pick<MapPanelProps, 'variable' | 'setVariable'>) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold">Layer</legend>
      <div className="mt-1 grid grid-cols-2 gap-1 rounded-md bg-(--sunken) p-1">
        {([['ts', 'Surface temperature'], ['ta', 'Air temperature (2 m)']] as const).map(([v, label]) => (
          <label key={v} className={`cursor-pointer rounded px-2 py-1.5 text-center text-sm ${variable === v ? 'bg-(--panel) font-semibold shadow-sm' : 'text-(--ink-2)'}`}>
            <input type="radio" name="variable" value={v} checked={variable === v} onChange={() => setVariable(v)} className="sr-only" />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function MapPanel(p: MapPanelProps) {
  const fr = p.cell != null ? CLASSES.map((c, i) => [CLASS_LABELS[c], p.grid.fractions[i][p.cell!]] as const) : []
  return (
    <div className="space-y-5 p-4">
      <p className="text-sm leading-relaxed text-(--ink-2)">
        Heat across {p.grid.placeName}, hour by hour, at 100 m. Surface temperature is what a thermal satellite sees; air temperature is what people feel.
      </p>
      <VariableToggle variable={p.variable} setVariable={p.setVariable} />
      <HourControls {...p} />
      <More label="More map options">
        <label className="block text-sm font-semibold">Show instead
          <select value={p.context} onChange={e => p.setContext(e.target.value as Context)} data-testid="context-layer" className="mt-1 w-full font-normal">
            <option value="">Temperature (above)</option>
            {Object.entries(CONTEXT_LABEL).filter(([k]) => p.v2 || !isServerContext(k as Context)).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          {p.contextError && <span role="alert" className="mt-1 block text-xs font-normal text-(--err-ink)">{p.contextError}</span>}
        </label>
        {p.grid.days.length > 1 && <label className="block text-sm font-semibold">Compare with another day
          <select value={p.cmpDate} onChange={e => p.setCmpDate(e.target.value)} data-testid="compare-day" disabled={!!p.context} className="mt-1 w-full font-normal">
            <option value="">No: show this day</option>
            {p.grid.days.filter(d => d.date !== p.date).map(d => <option key={d.date} value={d.date}>Difference from {prettyDate(d.date)}</option>)}
          </select>
          <span className="mt-1 block text-xs font-normal text-(--ink-2)">The map then shows this day minus the chosen day, at the same hour.</span>
        </label>}
        <div>
          <label htmlFor="opacity" className="text-sm font-semibold">Layer opacity</label>
          <input id="opacity" type="range" min={0.2} max={1} step={0.05} value={p.opacity} onChange={e => p.setOpacity(Number(e.target.value))}
            className="mt-1 w-full" aria-valuetext={`${Math.round(p.opacity * 100)} percent`} />
        </div>
      </More>
      <section aria-labelledby="cell-h" className="rounded-md border border-(--rule) bg-(--panel) p-3">
        <h2 id="cell-h" className="text-sm font-semibold">Selected cell</h2>
        {p.cell == null || !p.cellValues ? (
          <p className="mt-1 text-sm text-(--ink-2)">Click the map to see a 100 m cell's temperatures, surface mix and residents.</p>
        ) : (
          <div className="mt-2 text-sm" data-testid="cell-info">
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
              <dt className="text-(--ink-2)">Surface temp.</dt><dd className="font-semibold tabular-nums">{fmt(p.cellValues.ts)} °C</dd>
              <dt className="text-(--ink-2)">Air temp. (2 m)</dt><dd className="font-semibold tabular-nums">{fmt(p.cellValues.ta)} °C</dd>
              <dt className="text-(--ink-2)">Residents</dt><dd className="tabular-nums">{people(p.grid.population[p.cell])}</dd>
            </dl>
            <ul className="mt-2 space-y-0.5">
              {fr.filter(([, f]) => f >= 0.005).map(([label, f]) => (
                <li key={label} className="grid grid-cols-[7.5rem_1fr_2.5rem] items-center gap-2 text-xs">
                  <span>{label}</span>
                  <span className="h-2 rounded-sm bg-(--river)/70" style={{ width: `${f * 100}%` }} aria-hidden />
                  <span className="text-right tabular-nums">{Math.round(f * 100)} %</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
      <button className="uc-btn" onClick={p.onExportPng} disabled={p.exporting} data-testid="export-png">
        {p.exporting ? 'Preparing PNG…' : 'Download map as PNG'}
      </button>
    </div>
  )
}
