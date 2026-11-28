import { CLASSES, CLASS_LABELS, type GridInfo } from '../backend/types'
import { fmt, hourLabel, isNight, people } from '../lib/format'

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
      <div className="mt-0.5 flex justify-between text-xs text-[#3D4456]" aria-hidden><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
    </div>
  )
}

export function VariableToggle({ variable, setVariable }: Pick<MapPanelProps, 'variable' | 'setVariable'>) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold">Layer</legend>
      <div className="mt-1 grid grid-cols-2 gap-1 rounded-md bg-[#E9ECF1] p-1">
        {([['ts', 'Surface temperature'], ['ta', 'Air temperature (2 m)']] as const).map(([v, label]) => (
          <label key={v} className={`cursor-pointer rounded px-2 py-1.5 text-center text-sm ${variable === v ? 'bg-white font-semibold shadow-sm' : 'text-[#3D4456]'}`}>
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
      <p className="text-sm leading-relaxed text-[#3D4456]">
        Where {p.grid.placeName} heats up, hour by hour, at 100 m. Surface temperature is what a thermal satellite sees; air temperature is what people feel at 2 m.
      </p>
      <VariableToggle variable={p.variable} setVariable={p.setVariable} />
      <HourControls {...p} />
      <div>
        <label htmlFor="opacity" className="text-sm font-semibold">Layer opacity</label>
        <input id="opacity" type="range" min={0.2} max={1} step={0.05} value={p.opacity} onChange={e => p.setOpacity(Number(e.target.value))}
          className="mt-1 w-full" aria-valuetext={`${Math.round(p.opacity * 100)} percent`} />
      </div>
      <section aria-labelledby="cell-h" className="rounded-md border border-[#D5D9E0] bg-white p-3">
        <h2 id="cell-h" className="text-sm font-semibold">Selected cell</h2>
        {p.cell == null || !p.cellValues ? (
          <p className="mt-1 text-sm text-[#3D4456]">Click the map to see a 100 m cell's temperatures, surface mix and population.</p>
        ) : (
          <div className="mt-2 text-sm" data-testid="cell-info">
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
              <dt className="text-[#3D4456]">Surface temp.</dt><dd className="font-semibold tabular-nums">{fmt(p.cellValues.ts)} °C</dd>
              <dt className="text-[#3D4456]">Air temp. (2 m)</dt><dd className="font-semibold tabular-nums">{fmt(p.cellValues.ta)} °C</dd>
              <dt className="text-[#3D4456]">Residents</dt><dd className="tabular-nums">{people(p.grid.population[p.cell])}</dd>
            </dl>
            <ul className="mt-2 space-y-0.5">
              {fr.filter(([, f]) => f >= 0.005).map(([label, f]) => (
                <li key={label} className="grid grid-cols-[7.5rem_1fr_2.5rem] items-center gap-2 text-xs">
                  <span>{label}</span>
                  <span className="h-2 rounded-sm bg-[#2F6690]/70" style={{ width: `${f * 100}%` }} aria-hidden />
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
