import { useMemo } from 'react'
import type { Backend, DayFields, GridInfo } from '../backend/types'
import type { V2 } from '../backend/v2'
import { Loading } from '../components/States'
import { MiniMap, More, Page, Section, Table } from '../components/Ui'
import { extent, fmt, people } from '../lib/format'
import { useLoad } from '../lib/useLoad'

const HOUR = 14
const SEVERE = ['Extreme heat stress', 'Very strong heat stress']

/** How old an input was on the modelled day: "same day", "3 days", "4 years". Uses the latest date or year in the text. */
export function ageAt(acquired: string | undefined, date: string): string {
  const d = acquired?.match(/\d{4}-\d{2}-\d{2}/)?.[0]
  if (d) { const n = Math.round((Date.parse(date) - Date.parse(d)) / 864e5); return n === 0 ? 'same day' : `${Math.abs(n)} day${Math.abs(n) === 1 ? '' : 's'} ${n > 0 ? 'before' : 'after'}` }
  const y = acquired?.match(/\d{4}/g)?.map(Number).pop()
  if (!y) return '–'
  const n = Number(date.slice(0, 4)) - y
  return n === 0 ? 'same year' : `${Math.abs(n)} year${Math.abs(n) === 1 ? '' : 's'} ${n > 0 ? 'before' : 'after'}`
}

/** A duty-officer briefing for the selected day: every sentence is computed from this run, none typed in. */
const WHAT: Record<string, string> = {
  atlas: 'play the day hour by hour, find hotspots', hvi: 'who is exposed, and why', optimizer: 'which zones to cool first for a budget',
  validation: 'how far to trust the maps', reports: 'the heat action report, as PDF',
}

export function OverviewView({ backend, v2, grid, date, day, links, go }: {
  backend: Backend; v2: V2 | null; grid: GridInfo; date: string; day: DayFields | null; links: [string, string][]; go: (m: string) => void
}) {
  const hot = useLoad(() => backend.hotspots({ date, hour: HOUR, by: 'risk', n: 10, scenario: null }), [backend, date])
  const val = useLoad(() => backend.validation(date), [backend, date])
  const comfort = useLoad(v2 ? () => v2.comfort(date, HOUR, false) : null, [v2, date])
  const hvi = useLoad(v2 ? () => v2.hvi(date) : null, [v2, date])
  const em = useLoad(v2 ? () => v2.errormap() : null, [v2])

  const map = useMemo(() => {
    if (!day) return null
    const [lo, hi] = extent(day.ts[HOUR])
    return { values: day.ts[HOUR], scale: { kind: 'temp' as const, min: Math.floor(lo), max: Math.ceil(hi) } }
  }, [day])
  const top = hot.data?.[0]
  const severe = comfort.data?.classes.filter(c => SEVERE.includes(c.name)).reduce((s, c) => s + c.population, 0)
  const highHvi = new Set(hvi.data?.zones.filter(z => z.category === 'High' || z.category === 'Very high').map(z => z.zone_id))
  const overlap = hot.data && hvi.data ? hot.data.filter(z => highHvi.has(z.zoneId)).length : null
  const land = val.data?.landsat

  return (
    <Page wide title={`${grid.placeName}, ${date}`} lede={`${grid.placeName} at ${String(HOUR).padStart(2, '0')}:00 ${grid.tz} on the selected day. Every figure is computed by the model for this day.`}>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <div>{map ? <MiniMap grid={grid} values={map.values} scale={map.scale} title={`Surface temperature at ${HOUR}:00 ${grid.tz}, °C`} error={grid.uncertainty.tsDay} /> : <Loading what="Loading the day…" />}</div>
        <div className="space-y-4">
          <section aria-labelledby="brief-h" className="text-[15px] leading-relaxed" data-testid="briefing">
            <h2 id="brief-h" className="sr-only">Briefing</h2>
            {top ? <p>The 1 km zone with the highest heat risk is <strong>{top.name}</strong>: surface {fmt(top.meanTs)} °C, air {fmt(top.meanTa)} °C, with {people(top.population)} residents.</p> : <Loading what="Ranking zones…" />}
            {severe != null && <p className="mt-2"><strong>{people(severe)}</strong> residents are in very strong or extreme heat stress (UTCI, sun-exposed, modelled).</p>}
            {overlap != null && <p className="mt-2">{overlap} of these 10 highest-risk zones are also High or Very high on the heat vulnerability index{overlap === 0 ? ': heat and vulnerability peak in different places here, so the two maps should be read together' : ''}.</p>}
            {em.data?.available && <p className="mt-2">On held-out satellite days, the served surface maps place heat within the city to {fmt(em.data.pooled_pattern_rmse, 2)} °C RMSE (overall {fmt(em.data.pooled?.rmse, 2)} °C, bias {fmt(em.data.pooled?.bias, 1)} °C).</p>}
            {!v2 && land?.available && land.metrics && <p className="mt-2">On held-out satellite scenes, surface temperature RMSE is {fmt(land.metrics.rmse, 2)} °C.</p>}
          </section>
          <Section title="Where to go next">
            <ul className="space-y-1.5">
              {links.map(([m, name]) => (
                <li key={m}><button className="text-left font-medium text-(--river) underline-offset-2 hover:underline" onClick={() => go(m)}>{name}</button><span className="text-(--ink-2)">: {WHAT[m]}</span></li>
              ))}
            </ul>
          </Section>
        </div>
      </div>
      {hot.data && (
        <Section title={`Ten zones with the highest heat risk at ${HOUR}:00`}>
          <Table columns={['#', 'Zone', 'Surface', 'Air', 'Residents', ...(v2 ? ['HVI'] : [])]} numeric={[0, 2, 3, 4]}
            rows={hot.data.map(z => { const h = hvi.data?.zones.find(x => x.zone_id === z.zoneId); return [z.rank, z.name, `${fmt(z.meanTs)} °C`, `${fmt(z.meanTa)} °C`, people(z.population), ...(v2 ? [h?.category ?? '–'] : [])] })} />
          <p className="mt-2 text-xs text-(--ink-2)">Heat risk weighs a zone's surface temperature by how many people live there.{v2 && ' HVI –: too few residents to rank (HVI covers populated land cells only).'}</p>
        </Section>
      )}
      {(() => {
        const prov = hvi.data?.provenance ?? comfort.data?.provenance
        return prov && (
          <More label="How fresh is the data behind this day">
            <Table testId="freshness" columns={['Source', 'Acquired or period', 'Age on the modelled day']}
              rows={prov.sources.map(s => [s.name, s.acquired ?? '–', ageAt(s.acquired, date)])} />
            <p className="text-xs text-(--ink-2)">Run <span className="font-mono">{prov.run_id}</span> was processed {prov.processed.slice(0, 16).replace('T', ' ')} UTC. Satellite and weather inputs are from the modelled day; land cover, buildings and population are the latest open releases, so they can be years older.</p>
          </More>
        )
      })()}
    </Page>
  )
}
