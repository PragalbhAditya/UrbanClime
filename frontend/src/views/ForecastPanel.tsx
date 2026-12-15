import { useEffect, useMemo, useState } from 'react'
import type { V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { More, Provenance, Section, Segmented, Table, type MapModuleProps } from '../components/Ui'
import type { Scale } from '../lib/colors'
import { extent, fmt, hourLabel, people, prettyDate } from '../lib/format'
import { msg, useLoad } from '../lib/useLoad'
import { utciClassIndex } from './ComfortPanel'

const UTCI_CATS: Scale['cats'] = [
  { label: 'Extreme heat stress', rgb: [128, 0, 38] }, { label: 'Very strong heat stress', rgb: [215, 48, 39] },
  { label: 'Strong heat stress', rgb: [244, 109, 67] }, { label: 'Moderate heat stress', rgb: [253, 174, 97] },
  { label: 'No thermal stress', rgb: [102, 189, 99] }, { label: 'Cold stress', rgb: [69, 117, 180] },
]
const UTCI_MIN = [{ min_c: 46 }, { min_c: 38 }, { min_c: 32 }, { min_c: 26 }, { min_c: 9 }, { min_c: -999 }]

/** A job button that runs a server job to completion and reports each step. */
function JobButton({ label, run, disabledReason }: { label: string; run: (onStep: (s: string) => void) => Promise<unknown>; disabledReason?: string }) {
  const [state, setState] = useState<{ busy: boolean; step: string; error: string | null }>({ busy: false, step: '', error: null })
  if (disabledReason) return <p className="rounded-md bg-(--warn-bg) p-2 text-xs text-(--warn-ink)">{disabledReason}</p>
  return (
    <div>
      <button className="uc-btn uc-btn-primary" disabled={state.busy} onClick={async () => {
        setState({ busy: true, step: 'Starting', error: null })
        try { await run(step => setState(s => ({ ...s, step }))); setState({ busy: false, step: '', error: null }) } catch (e) { setState({ busy: false, step: '', error: msg(e) }) }
      }}>{state.busy ? `${state.step}…` : label}</button>
      {state.error && <ErrorBox title="The job did not finish" message={state.error} />}
    </div>
  )
}

export function ForecastPanel(p: MapModuleProps & { v2: V2; synthetic: boolean; isPlace: boolean }) {
  const [day, setDay] = useState(0)
  const [view, setView] = useState<'utci_max' | 'ta_max'>('utci_max')
  const fc = useLoad(() => p.v2.forecast(day), [p.v2, day])
  const hist = useLoad(() => p.v2.history(), [p.v2])
  const f = fc.data
  const d = f?.available ? f.days?.[day] : undefined

  const layer = useMemo(() => {
    if (!f?.available || !f.maps) return null
    if (view === 'ta_max') {
      const [lo, hi] = extent(f.maps.ta_max)
      return { values: f.maps.ta_max, scale: { kind: 'temp', min: Math.floor(lo), max: Math.ceil(hi) } as Scale, title: `Forecast daily maximum air temperature (2 m), ${d && prettyDate(d.date)}` }
    }
    return { values: utciClassIndex(f.maps.utci_max, UTCI_MIN), scale: { kind: 'seq', min: 0, max: 5, cats: UTCI_CATS } as Scale, title: `Forecast worst heat stress (daily max UTCI), ${d && prettyDate(d.date)}` }
  }, [f, view, d])
  useEffect(() => { p.onLayer(layer && { ...layer, error: 'Model output from a weather forecast, not an official warning. Physics only; forecast weather errors add to the model error.' }) }, [layer])   // eslint-disable-line react-hooks/exhaustive-deps

  const staleDays = f?.weather ? Math.floor((Date.now() - Date.parse(f.weather.issued_utc)) / 864e5) : 0
  const realOnly = p.synthetic ? 'Needs real data: the sample city is synthetic, so there is no real weather to forecast or station record to read. Run the server with MODE=real.' : undefined
  return (
    <div className="space-y-5 p-4">
      <p className="text-sm leading-relaxed text-(--ink-2)">
        Heat stress for the next days, modelled street by street from an open weather forecast, and the measured record at Patna airport.
      </p>
      {f && <p role="note" className="rounded-md border border-(--warn-rule) bg-(--warn-bg) p-2 text-xs text-(--warn-ink)" data-testid="forecast-disclaimer">{f.disclaimer}</p>}
      {fc.error && <ErrorBox title="Outlook did not load" message={fc.error} onRetry={fc.reload} />}
      {fc.loading && !f && <Loading what="Loading the outlook…" />}
      {f && !f.available && (
        <div className="space-y-2 text-sm">
          <p className="text-(--ink-2)">No outlook has been computed yet. Computing one downloads the forecast for this area from Open-Meteo and runs the model for each day (about a minute).</p>
          <JobButton label="Compute the outlook" disabledReason={realOnly} run={async onStep => { await p.v2.runJob('forecast', undefined, onStep); fc.reload() }} />
        </div>
      )}
      {f?.available && f.days && d && <>
        <fieldset>
          <legend className="text-sm font-semibold">Day</legend>
          <div className="mt-1 flex flex-wrap gap-1">
            {f.days.map((x, i) => (
              <button key={x.date} className={`uc-btn px-2 py-1 text-xs ${i === day ? 'uc-btn-primary' : ''}`} aria-pressed={i === day} onClick={() => setDay(i)}>
                {prettyDate(x.date).slice(0, -5)}<span className="block font-normal">{fmt(x.max_utci_c, 0)} °C UTCI</span>
              </button>
            ))}
          </div>
        </fieldset>
        <Segmented name="fc-view" label="Map shows" value={view} onChange={setView} options={[['utci_max', 'Heat stress'], ['ta_max', 'Air temperature']]} />
        <Section title={`${prettyDate(d.date)}: ${d.top_category}`}>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5 tabular-nums">
            <dt className="text-(--ink-2)">Hottest cell, air</dt><dd>{fmt(d.max_ta_c)} °C</dd>
            <dt className="text-(--ink-2)">Area mean of daily max</dt><dd>{fmt(d.mean_max_ta_c)} °C</dd>
            <dt className="text-(--ink-2)">Worst UTCI</dt><dd>{fmt(d.max_utci_c)} °C</dd>
            <dt className="text-(--ink-2)">Peak hour</dt><dd>{hourLabel(d.peak_hour)} {p.grid.tz}</dd>
          </dl>
          <p className="mt-2"><span className="font-medium">Suggested preparation:</span> {d.advice}</p>
          {d.priority_zones.length > 0 && <div className="mt-2"><Table columns={['Zone', 'Residents ≥ very strong', 'Mean max UTCI']} numeric={[1, 2]}
            rows={d.priority_zones.slice(0, 8).map(z => [z.name, people(z.population_very_strong), `${fmt(z.mean_max_utci)} °C`])} /></div>}
        </Section>
        {f.skill && (
          <More label="How accurate is the forecast weather?">
            {f.skill.available && f.skill.by_lead ? <>
              <p className="text-xs text-(--ink-2)">Daily maximum air temperature at Patna airport: archived forecasts against the measured record, {f.skill.months}, {f.skill.period?.join(' to ')}, {f.skill.by_lead[0]?.n} days per lead.</p>
              <div data-testid="forecast-skill"><Table columns={['Lead', 'RMSE', 'Bias', '≥ 40 °C caught', 'False alarms']} numeric={[1, 2, 3, 4]}
                rows={f.skill.by_lead.map(r => [r.lead_days === 0 ? 'Same day' : `+${r.lead_days} day${r.lead_days > 1 ? 's' : ''}`, `${fmt(r.rmse)} °C`, `${r.bias > 0 ? '+' : ''}${fmt(r.bias)} °C`,
                  `${r.hits_40} of ${r.hot_days_observed}`, r.false_alarms_40])} /></div>
              <p className="text-xs text-(--ink-2)">{f.skill.source}. {f.skill.note}</p>
            </> : <p className="text-xs text-(--ink-2)">{f.skill.note}</p>}
          </More>
        )}
        <More label="Forecast source and IMD reference">
          <p className="text-xs text-(--ink-2)">{f.weather?.source}, issued {f.weather?.issued_utc.slice(0, 16).replace('T', ' ')} UTC, {f.weather?.lattice_points} forecast points. {f.model}.</p>
          <p className="text-xs text-(--ink-2)">IMD reference (modelled, not an IMD declaration): {d.imd_reference.note}</p>
        </More>
        {staleDays >= 1 && <p role="note" className="text-sm text-(--warn-ink)" data-testid="forecast-stale">This outlook was issued {staleDays} day{staleDays > 1 ? 's' : ''} ago. Refresh it for the days ahead.</p>}
        <JobButton label="Refresh the outlook" disabledReason={realOnly} run={async onStep => { await p.v2.runJob('forecast', undefined, onStep); fc.reload() }} />
        <Provenance p={f.provenance} />
      </>}
      <section aria-labelledby="hist-h" className="space-y-2 text-sm">
        <h2 id="hist-h" className="font-semibold">Measured heat at Patna airport</h2>
        {hist.error && <ErrorBox title="History did not load" message={hist.error} onRetry={hist.reload} />}
        {hist.data && !hist.data.available && <>
          {!realOnly && <p className="text-(--ink-2)">No station record downloaded yet. It comes from Iowa Environmental Mesonet (METAR, 2000 to today) and takes a minute or two.</p>}
          <JobButton label="Download the station record" disabledReason={realOnly ?? (p.isPlace ? 'Station history is wired for Patna airport only; this map view is elsewhere.' : undefined)}
            run={async onStep => { await p.v2.runJob('history', undefined, onStep); hist.reload() }} />
        </>}
        {hist.data?.available && hist.data.by_year && <>
          <p className="text-xs text-(--ink-2)">{hist.data.station}, {hist.data.source}. {hist.data.period?.join(' to ')}, {hist.data.days} days.</p>
          <Table columns={['Year', 'Days ≥ 40 °C', '≥ 45 °C', 'Hottest', 'Days with data']} numeric={[1, 2, 3, 4]}
            rows={Object.entries(hist.data.by_year).slice(-10).reverse().map(([y, r]) => [y, r.ge40, r.ge45, `${fmt(r.max)} °C`, r.days_with_data])} />
          {hist.data.spells && hist.data.spells.length > 0 && <p className="text-xs text-(--ink-2)">Latest hot spells (3 or more consecutive days ≥ 40 °C): {hist.data.spells.slice(-4).map(s => `${s.start} to ${s.end} (${s.days} d, max ${fmt(s.max_c)} °C)`).join('; ')}.</p>}
          <p className="text-xs text-(--ink-2)">{hist.data.note}</p>
        </>}
      </section>
    </div>
  )
}
