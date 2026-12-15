import { useEffect, useState } from 'react'
import { ApiError, toLatLng } from '../backend/api'
import type { Optimized, V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { More, Provenance, Segmented, Table, money, type MapModuleProps } from '../components/Ui'
import { deltaScale } from '../lib/colors'
import { fmt, hourLabel, people } from '../lib/format'
import { msg, useLoad } from '../lib/useLoad'

export const TYPE_LABEL: Record<string, string> = {
  trees: 'Street trees', park: 'Parks', water: 'Water bodies', cool_roof: 'Cool roofs', green_roof: 'Green roofs', depave: 'Depaving', greening: 'Greening bare land',
}
const PLAN_ORDER = ['max_cooling', 'equity', 'cost_effective', 'water_wise']
const range = (r: [number, number], f: (v: number) => string) => `${f(r[0])} to ${f(r[1])}`
/** Ray casting: is [lat, lng] inside the ring? */
export function inRing([y, x]: [number, number], ring: [number, number][]) {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [yi, xi] = ring[i], [yj, xj] = ring[j]
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
  }
  return inside
}

export function OptimizerPanel(p: MapModuleProps & { v2: V2 }) {
  const [crore, setCrore] = useState(5)
  const [scoreHour, setScoreHour] = useState(14)
  const [types, setTypes] = useState<string[]>(Object.keys(TYPE_LABEL))
  const [maxZones, setMaxZones] = useState('')
  const [waterCap, setWaterCap] = useState('')
  const [areaCap, setAreaCap] = useState('')
  const [canopyCap, setCanopyCap] = useState('')
  const [maintCap, setMaintCap] = useState('')
  const [res, setRes] = useState<Optimized | null>(null)
  const [plan, setPlan] = useState('max_cooling')
  const [mapVar, setMapVar] = useState<'ts' | 'ta'>('ts')
  const [where, setWhere] = useState<'any' | 'high' | 'pick'>('any')
  const [targets, setTargets] = useState<string[]>([])
  const hvi = useLoad(where !== 'any' ? () => p.v2.hvi(p.date) : null, [p.v2, p.date, where !== 'any'])
  const highIds = hvi.data?.zones.filter(z => z.category === 'High' || z.category === 'Very high').map(z => z.zone_id) ?? []
  // While picking, a map click adds or removes the zone under it.
  useEffect(() => {
    if (where !== 'pick' || !p.picked || !hvi.data) return
    const z = hvi.data.zones.find(z => inRing(p.picked!.at, toLatLng(z.polygon)))
    if (z) { setTargets(t => t.includes(z.zone_id) ? t.filter(x => x !== z.zone_id) : [...t, z.zone_id]); p.onZone(toLatLng(z.polygon)) }
  }, [p.picked])   // eslint-disable-line react-hooks/exhaustive-deps
  const zoneIds = where === 'any' ? undefined : where === 'high' ? highIds : targets
  const whereReady = where === 'any' || (!!hvi.data && !!zoneIds?.length)
  const [state, setState] = useState<{ busy: string | null; error: string | null }>({ busy: null, error: null })

  const request = () => ({ date: p.date, hour: scoreHour, budget: crore * 1e7, types, zone_ids: zoneIds,
    caps: { max_zones: maxZones ? Number(maxZones) : null, water_lpd: waterCap ? Number(waterCap) * 1000 : null,
      area_m2: areaCap ? Number(areaCap) * 1e4 : null, canopy_m2: canopyCap ? Number(canopyCap) * 1e4 : null, maintenance: maintCap ? Number(maintCap) * 1e5 : null } })

  async function optimize() {
    setState({ busy: 'Solving the four plans', error: null })
    try {
      let r: Optimized
      try { r = await p.v2.optimize(request()) } catch (e) {
        if (!(e instanceof ApiError && e.code === 'needs_precompute')) throw e
        // The first plan for a day and hour simulates every measure in every zone once; the server caches it.
        await p.v2.runJob('optimizer', { date: p.date, hour: scoreHour },
          step => setState({ busy: `First plan for this day and hour, one to three minutes: ${step}`, error: null }))
        r = await p.v2.optimize(request())
      }
      setRes(r); setPlan(PLAN_ORDER.find(k => r.plans[k]) ?? 'max_cooling'); setState({ busy: null, error: null })
    } catch (e) { setState({ busy: null, error: msg(e) }) }
  }

  const sel = res?.plans[plan]
  useEffect(() => {
    if (!sel) { p.onLayer(null); return }
    const values = mapVar === 'ts' ? sel.delta_ts : sel.delta_ta
    p.onLayer({ values, scale: deltaScale([values]), error: 'Modelled with the low/high-effect assumption sets shown in the plan; not a measured outcome.',
      title: `Change in ${mapVar === 'ts' ? 'surface temperature' : 'air temperature (2 m)'} at ${hourLabel(res!.hour)} if this plan is built` })
  }, [sel, mapVar])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setRes(null); setTargets([]) }, [p.date])

  return (
    <div className="space-y-5 p-4">
      <p className="text-sm leading-relaxed text-(--ink-2)">
        Given a budget, which 1 km zones should get which cooling measure? You get four alternative plans, each built for a different priority, with at most one measure per zone.
      </p>
      <p role="note" className="rounded-md border border-(--warn-rule) bg-(--warn-bg) p-2 text-xs text-(--warn-ink)" data-testid="cost-note">
        Unit costs are placeholders, not quotations. Replace them with the municipal schedule of rates before budgeting from a plan.
      </p>
      <fieldset className="space-y-4">
        <legend className="sr-only">Budget and limits</legend>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-sm font-semibold">Budget, ₹ crore
            <input type="number" min={0.1} step={0.5} value={crore} onChange={e => setCrore(Number(e.target.value))} className="mt-1 w-full font-normal" data-testid="budget" />
          </label>
          <label className="block text-sm font-semibold">Score cooling at
            <select value={scoreHour} onChange={e => setScoreHour(Number(e.target.value))} className="mt-1 w-full font-normal">
              {[12, 13, 14, 15, 16, 17].map(h => <option key={h} value={h}>{hourLabel(h)}</option>)}
            </select>
          </label>
        </div>
        <Segmented name="where" label="Where" value={where} onChange={setWhere}
          options={[['any', 'Any zone'], ['high', 'High HVI zones'], ['pick', 'Zones I choose']]} />
        {where === 'high' && <p className="text-xs text-(--ink-2)">{hvi.data ? `${highIds.length} zones rated High or Very high on the equal-weight HVI.` : hvi.error ?? 'Loading the HVI…'}</p>}
        {where === 'pick' && (
          <div className="space-y-1 text-xs text-(--ink-2)" data-testid="targets">
            <p>Click zones on the map to add or remove them, or pick from the list (Ctrl/⌘-click for several).</p>
            {hvi.error && <p role="alert" className="text-(--err-ink)">{hvi.error}</p>}
            <select multiple size={6} value={targets} aria-label="Target zones" data-testid="target-zones"
              onChange={e => setTargets(Array.from(e.target.selectedOptions, o => o.value))}
              className="w-full text-(--ink)">
              {hvi.data?.zones.map(z => <option key={z.zone_id} value={z.zone_id}>{z.name}: {z.category} HVI, {people(z.population)} residents</option>)}
            </select>
            <p>{targets.length} zone{targets.length === 1 ? '' : 's'} chosen{targets.length ? '' : ': choose at least one'}. {targets.length > 0 && <button className="underline" onClick={() => setTargets([])}>Clear</button>}</p>
          </div>
        )}
        <More label="Measures and limits (optional)">
          <div>
            <p className="text-sm font-semibold">Measures allowed</p>
            <div className="mt-1 grid grid-cols-2 gap-x-2 gap-y-0.5 text-sm">
              {Object.entries(TYPE_LABEL).map(([t, label]) => (
                <label key={t} className="flex items-center gap-1.5"><input type="checkbox" checked={types.includes(t)} onChange={e => setTypes(ts => e.target.checked ? [...ts, t] : ts.filter(x => x !== t))} />{label}</label>
              ))}
            </div>
            {!types.length && <p role="alert" className="mt-1 text-xs text-(--err-ink)">Allow at least one measure.</p>}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <label className="block text-sm">Most zones <input type="number" min={1} value={maxZones} placeholder="no limit" onChange={e => setMaxZones(e.target.value)} className="mt-1 w-full" /></label>
            <label className="block text-sm">Most water, m³/day <input type="number" min={0} value={waterCap} placeholder="no limit" onChange={e => setWaterCap(e.target.value)} className="mt-1 w-full" /></label>
            <label className="block text-sm">Most treated land, ha <input type="number" min={0} value={areaCap} placeholder="no limit" onChange={e => setAreaCap(e.target.value)} className="mt-1 w-full" data-testid="cap-area" /></label>
            <label className="block text-sm">Most new tree canopy, ha <input type="number" min={0} value={canopyCap} placeholder="no limit" onChange={e => setCanopyCap(e.target.value)} className="mt-1 w-full" /></label>
            <label className="col-span-2 block text-sm">Most maintenance, ₹ lakh per year <input type="number" min={0} value={maintCap} placeholder="no limit" onChange={e => setMaintCap(e.target.value)} className="mt-1 w-full" /></label>
          </div>
        </More>
      </fieldset>
      <button className="uc-btn uc-btn-primary" onClick={optimize} disabled={!!state.busy || !types.length || !(crore > 0) || !whereReady} data-testid="optimize">
        {state.busy ? 'Working…' : 'Find plans'}
      </button>
      {state.error && <ErrorBox title="No plan" message={state.error} />}
      {state.busy && <Loading what={`${state.busy}…`} />}
      {res && !res.available && <ErrorBox title="No feasible plan" message={res.note ?? 'The constraints exclude every option.'} />}
      {res?.available && sel && <>
        <div>
          <p className="text-sm font-semibold">Plan</p>
          <div role="tablist" aria-label="Plans" className="mt-1 grid grid-cols-2 gap-1 rounded-md bg-(--sunken) p-1">
            {PLAN_ORDER.filter(k => res.plans[k]).map(k => (
              <button key={k} role="tab" aria-selected={plan === k} onClick={() => setPlan(k)}
                className={`rounded px-2 py-1 text-sm ${plan === k ? 'bg-(--panel) font-semibold shadow-sm' : 'text-(--ink-2) hover:text-(--ink)'}`}>{res.plans[k].label.split(' — ')[0]}</button>
            ))}
          </div>
        </div>
        <Segmented name="plan-map" label="Map shows the change in" value={mapVar} onChange={setMapVar}
          options={[['ts', 'Surface temperature'], ['ta', 'Air temperature (2 m)']]} />
        <section className="space-y-2 text-sm" data-testid="plan">
          <p className="text-(--ink-2)">{sel.label}.</p>
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 tabular-nums">
            <dt className="text-(--ink-2)">Capital</dt><dd>{money(sel.capital, sel.currency)}</dd>
            <dt className="text-(--ink-2)">Maintenance per year</dt><dd>{money(sel.maintenance_per_year, sel.currency)}</dd>
            <dt className="text-(--ink-2)">Residents whose air cools ≥ 0.1 °C</dt><dd>{people(sel.population_benefited)} <span className="text-xs text-(--ink-2)">({range(sel.population_benefited_range, people)})</span></dd>
            <dt className="text-(--ink-2)">of them under-5 or older</dt><dd>{people(sel.vulnerable_benefited)}</dd>
            <dt className="text-(--ink-2)">Residents whose surface cools ≥ 1 °C</dt><dd>{people(sel.population_surface_cooled)} <span className="text-xs text-(--ink-2)">({range(sel.population_surface_cooled_range, people)})</span></dd>
            <dt className="text-(--ink-2)">Person-degrees of cooling</dt><dd>{Math.round(sel.person_degc).toLocaleString('en-IN')} <span className="text-xs text-(--ink-2)">({range(sel.person_degc_range, v => Math.round(v).toLocaleString('en-IN'))})</span></dd>
            <dt className="text-(--ink-2)">Largest cooling, air / surface</dt><dd>{fmt(sel.max_cooling_c.ta, 2)} / {fmt(sel.max_cooling_c.ts)} °C</dd>
            <dt className="text-(--ink-2)">Added water use</dt><dd>{Math.round(sel.water_lpd / 1000).toLocaleString('en-IN')} m³/day</dd>
            <dt className="text-(--ink-2)">Air cooling in High/Very high HVI cells</dt><dd>{sel.high_hvi_share == null ? '–' : `${Math.round(sel.high_hvi_share * 100)} %`}</dd>
            <dt className="text-(--ink-2)">Cost per resident, air ≥ 0.1 °C / surface ≥ 1 °C</dt>
            <dd>{money(sel.cost_per_person_benefited, sel.currency)} / {money(sel.population_surface_cooled ? sel.capital / sel.population_surface_cooled : null, sel.currency)}</dd>
          </dl>
          <Table columns={['Zone', 'Measure', 'Area', 'Capital', 'HVI']} numeric={[2, 3, 4]} testId="allocation"
            rows={sel.allocation.map(a => [a.name, TYPE_LABEL[a.type] ?? a.type, `${fmt(a.treated_m2 / 1e4, 1)} ha`, money(a.capital, sel.currency), fmt(a.hvi, 2)])}
            onRow={i => p.onZone(toLatLng(sel.allocation[i].polygon), true)} />
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-(--ink-2)">{res.notes.map(n => <li key={n}>{n}</li>)}<li>{res.cost_source}</li></ul>
        </section>
        <Provenance p={res.provenance} />
      </>}
    </div>
  )
}
