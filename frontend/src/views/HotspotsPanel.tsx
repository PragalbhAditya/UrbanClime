import type { ZoneRow } from '../backend/types'
import { fmt, hourLabel, people } from '../lib/format'
import { Empty, ErrorBox, Loading } from '../components/States'

export interface HotspotsProps {
  rows: ZoneRow[] | null
  loading: boolean
  error: string | null
  by: 'temperature' | 'risk'
  setBy: (b: 'temperature' | 'risk') => void
  hour: number
  tz: string
  selected: string | null
  onSelect: (z: ZoneRow) => void
  onExport: () => void
  scenarioAvailable: boolean
  useScenario: boolean
  setUseScenario: (v: boolean) => void
  riskFormula: string
}

export function HotspotsPanel(p: HotspotsProps) {
  return (
    <div className="space-y-4 p-4">
      <p className="text-sm text-(--ink-2)">The 20 hottest 1 km zones at {hourLabel(p.hour)} {p.tz}. Rank them by heat, or by heat risk, which weighs in how many people live there.</p>
      <div className="flex flex-wrap items-end gap-3">
        <fieldset>
          <legend className="text-sm font-semibold">Rank by</legend>
          <div className="mt-1 flex gap-1 rounded-md bg-(--sunken) p-1">
            {(['temperature', 'risk'] as const).map(b => (
              <label key={b} className={`cursor-pointer rounded px-3 py-1 text-sm ${p.by === b ? 'bg-(--panel) font-semibold shadow-sm' : 'text-(--ink-2)'}`}>
                <input type="radio" name="rankby" value={b} checked={p.by === b} onChange={() => p.setBy(b)} className="sr-only" />
                {b === 'temperature' ? 'Temperature' : 'Heat risk'}
              </label>
            ))}
          </div>
        </fieldset>
        {p.scenarioAvailable && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={p.useScenario} onChange={e => p.setUseScenario(e.target.checked)} />
            With current what-if scenario
          </label>
        )}
        <button className="uc-btn ml-auto" onClick={p.onExport} disabled={!p.rows?.length} data-testid="export-csv">Download CSV</button>
      </div>
      {p.error ? <ErrorBox title="Could not rank zones" message={p.error} /> : p.loading && !p.rows ? <Loading what="Ranking zones…" /> : !p.rows?.length ? (
        <Empty>No zones to rank for this hour.</Empty>
      ) : (
        <div className="overflow-x-auto rounded-md border border-(--rule) bg-(--panel)">
          <table className="w-full text-sm" data-testid="hotspot-table">
            <caption className="sr-only">Top zones by {p.by}. Select a row to show the zone on the map.</caption>
            <thead className="bg-(--sunken) text-left text-xs text-(--ink-2)">
              <tr>
                <th scope="col" className="px-2 py-2">#</th>
                <th scope="col" className="px-2 py-2">Zone</th>
                <th scope="col" className="px-2 py-2 text-right">Mean Ts</th>
                <th scope="col" className="px-2 py-2 text-right">Peak Ts</th>
                <th scope="col" className="px-2 py-2 text-right">Mean Ta</th>
                <th scope="col" className="px-2 py-2 text-right">Exposed</th>
                <th scope="col" className="px-2 py-2 text-right">Risk</th>
              </tr>
            </thead>
            <tbody>
              {p.rows.map(z => (
                <tr key={z.zoneId} tabIndex={0} aria-selected={p.selected === z.zoneId}
                  onClick={() => p.onSelect(z)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); p.onSelect(z) } }}
                  className={`cursor-pointer border-t border-(--rule-2) hover:bg-(--sunken) ${p.selected === z.zoneId ? 'bg-(--sunken)' : ''}`}>
                  <td className="px-2 py-1.5 tabular-nums">{z.rank}</td>
                  <td className="px-2 py-1.5">{z.name}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{fmt(z.meanTs)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{fmt(z.peakTs)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{fmt(z.meanTa)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{people(z.exposed)}</td>
                  <td className="px-2 py-1.5 text-right font-semibold tabular-nums">{fmt(z.risk, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs leading-relaxed text-(--ink-2)">Temperatures in °C. {p.riskFormula} Zones that are mostly river are left out.</p>
    </div>
  )
}
