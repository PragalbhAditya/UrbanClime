import { Fragment, useEffect, useMemo, useState } from 'react'
import { toLatLng } from '../backend/api'
import type { Component, Hvi, V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { More, Provenance, Segmented, Table, type MapModuleProps } from '../components/Ui'
import { OKABE, steps, type Scale } from '../lib/colors'
import { fmt, people } from '../lib/format'
import { useLoad } from '../lib/useLoad'

type View = 'hvi' | 'category' | 'dominant' | 'stability' | `component_${Component}`
const COMPS: Component[] = ['hazard', 'exposure', 'sensitivity', 'adaptive']

export function hviScale(view: View, d: Hvi): { scale: Scale; title: string } {
  if (view === 'category') return { scale: { kind: 'seq', min: 0, max: 4, cats: d.categories.map((label, i) => ({ label, rgb: steps(5)[i] })) }, title: 'Heat vulnerability category (quintiles of this area)' }
  if (view === 'dominant') return { scale: { kind: 'seq', min: 0, max: 3, cats: d.components.map((c, i) => ({ label: d.labels[c], rgb: OKABE[i] })) }, title: 'Component that contributes most to each cell’s HVI' }
  if (view === 'stability') return { scale: { kind: 'seq', min: 0, max: 1, unit: 'share' }, title: 'Stability: share of weight and hazard-error draws keeping the cell in the top fifth' }
  if (view === 'hvi') return { scale: { kind: 'seq', min: 0, max: 1, unit: 'index' }, title: 'Heat Vulnerability Index (0 = least, 1 = most vulnerable here)' }
  const c = view.replace('component_', '') as Component
  return { scale: { kind: 'seq', min: 0, max: 1, unit: 'rank' }, title: `${d.labels[c]}: mean percentile rank of its indicators` }
}

export function HviPanel(p: MapModuleProps & { v2: V2 }) {
  const [weights, setWeights] = useState<Record<Component, number>>({ hazard: 0.25, exposure: 0.25, sensitivity: 0.25, adaptive: 0.25 })
  const [view, setView] = useState<View>('hvi')
  const [zone, setZone] = useState<string | null>(null)
  const [only, setOnly] = useState('')        // '' = every category
  const total = COMPS.reduce((s, c) => s + weights[c], 0)
  const { data, error, loading, reload } = useLoad(total > 0 ? () => p.v2.hvi(p.date, weights) : null, [p.v2, p.date, weights], 350)
  const layer = useMemo(() => {
    if (!data) return null
    const ci = data.categories.indexOf(only), cat = data.maps.category
    return { values: ci < 0 ? data.maps[view] : data.maps[view].map((v, i) => (cat[i] === ci ? v : NaN)), ...hviScale(view, data) }
  }, [data, view, only])
  const shown = data ? data.zones.filter(z => !only || z.category === only) : []

  useEffect(() => {
    if (layer) p.onLayer({ ...layer, error: view === 'hvi' || view === 'category' ? `Rank stability across ${data!.sensitivity.draws} draws: median Spearman ${fmt(data!.sensitivity.spearman_median, 2)}.` : '' })
  }, [layer])   // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-5 p-4">
      <p className="text-sm leading-relaxed text-(--ink-2)">
        Who is most exposed to heat, and why. The index ranks places in this area against each other; it is not a probability of illness or death.
      </p>
      <Segmented name="hvi-view" label="Map shows" value={view} onChange={setView}
        options={[['hvi', 'Index'], ['category', 'Category'], ['dominant', 'Main driver'], ['stability', 'Stability']]} />
      {data && <label className="block text-sm font-semibold">Show only
        <select value={only} onChange={e => setOnly(e.target.value)} data-testid="hvi-only" className="mt-1 w-full font-normal">
          <option value="">Every category</option>
          {[...data.categories].reverse().map(c => <option key={c} value={c}>{c} ({data.zones.filter(z => z.category === c).length} zones)</option>)}
        </select>
      </label>}
      <More label="Components and weights">
        <p className="text-xs text-(--ink-2)">The index combines four components, each a percentile rank among populated land cells. Equal weights are the default; change them to test how much the ranking depends on that choice.</p>
        <Segmented name="hvi-comp" label="Map one component" value={view} onChange={setView}
          options={COMPS.map(c => [`component_${c}` as View, (data?.labels[c] ?? c).split(' ').slice(-1)[0].replace(/^./, s => s.toUpperCase())] as const)} />
        <fieldset>
          <legend className="text-sm font-semibold">Weights</legend>
          {COMPS.map(c => (
            <label key={c} className="mt-2 block text-sm">
              <span className="flex justify-between"><span>{data?.labels[c] ?? c}</span><span className="tabular-nums text-(--ink-2)">{total ? Math.round((weights[c] / total) * 100) : 0} %</span></span>
              <input type="range" min={0} max={1} step={0.05} value={weights[c]} className="w-full" data-testid={`w-${c}`}
                onChange={e => setWeights(w => ({ ...w, [c]: Number(e.target.value) }))} aria-valuetext={`${Math.round((weights[c] / (total || 1)) * 100)} percent`} />
            </label>
          ))}
          {total === 0 && <p role="alert" className="text-xs text-(--err-ink)">At least one weight must be above zero.</p>}
          <button className="uc-btn mt-2" onClick={() => setWeights({ hazard: 0.25, exposure: 0.25, sensitivity: 0.25, adaptive: 0.25 })}>Reset to equal weights</button>
        </fieldset>
      </More>
      {error && <ErrorBox title="HVI did not load" message={error} onRetry={reload} />}
      {loading && !data && <Loading what="Computing the index and its sensitivity (about 2 s on real data)…" />}
      {data && <>
        <section aria-labelledby="hvi-zones">
          <h2 id="hvi-zones" className="text-sm font-semibold">Most vulnerable 1 km zones{only && `, ${only} only`} {loading && <span className="font-normal text-(--ink-2)">(updating…)</span>}</h2>
          <p className="text-xs text-(--ink-2)">Select a row to outline the zone. Confidence: share of draws in which the zone stays in the top 20.</p>
          <div className="mt-2"><Table testId="hvi-table" columns={['#', 'Zone', 'HVI', 'Driver', 'Conf.']} numeric={[0, 2, 4]}
            rows={shown.slice(0, 15).map(z => [z.rank, <span className={zone === z.zone_id ? 'font-semibold' : ''}><span className="whitespace-nowrap">{z.name}</span><span className="block text-xs text-(--ink-2)">{z.category}, {people(z.population)} residents</span></span>,
              fmt(z.hvi, 2), z.dominant_label.split(' ').slice(-1)[0].replace(/^./, c => c.toUpperCase()), `${Math.round(z.confidence_top20 * 100)} %`])}
            onRow={i => { const z = shown[i]; setZone(z.zone_id); p.onZone(toLatLng(z.polygon), true) }} /></div>
          {zone && (() => { const z = data.zones.find(x => x.zone_id === zone)!; return (
            <div className="mt-2 rounded-md border border-(--rule) bg-(--panel) p-3 text-sm" data-testid="hvi-zone">
              <p className="font-semibold">{z.name}: {z.category}</p>
              <dl className="mt-1 grid grid-cols-2 gap-x-3 text-xs">
                {COMPS.map(c => <Fragment key={c}><dt className="text-(--ink-2)">{data.labels[c]}</dt><dd className="tabular-nums">{fmt(z.components[c], 2)}</dd></Fragment>)}
                <dt className="text-(--ink-2)">Mean surface temp.</dt><dd className="tabular-nums">{fmt(z.mean_ts)} °C</dd>
                <dt className="text-(--ink-2)">Under-5 and older residents</dt><dd className="tabular-nums">{people(z.vulnerable)}</dd>
              </dl>
              <p className="mt-2"><span className="font-medium">Suggested first action:</span> {z.recommendation}.</p>
            </div>) })()}
        </section>
        <More label="How robust is the ranking?">
          <p className="text-sm text-(--ink-2)">{data.sensitivity.draws} random weight sets plus hazard noise equal to the measured model error ({fmt(data.sensitivity.hazard_noise_c.ts, 2)} °C surface, {fmt(data.sensitivity.hazard_noise_c.ta, 2)} °C air). Rank correlation with the ranking above: median {fmt(data.sensitivity.spearman_median, 2)}, 5th percentile {fmt(data.sensitivity.spearman_p05, 2)}.</p>
          <ul className="space-y-0.5 text-xs">
            {data.sensitivity.one_at_a_time.map(o => <li key={o.dropped}>Without {data.labels[o.dropped as Component]?.toLowerCase() ?? o.dropped}: rank correlation {fmt(o.spearman, 2)}</li>)}
          </ul>
        </More>
        <More label="Indicators used, and what is missing">
          <ul className="list-disc pl-4 text-xs text-(--ink-2)">{COMPS.map(c => <li key={c}>{data.labels[c]}: {data.indicators[c].join(', ').replace(/_/g, ' ')}</li>)}</ul>
          <p className="text-xs text-(--ink-2)">Not included (no open data at 100 m): {data.excluded.join('; ')}.</p>
          <p className="text-xs text-(--ink-2)">{data.note}</p>
        </More>
        <Provenance p={data.provenance} />
      </>}
    </div>
  )
}
