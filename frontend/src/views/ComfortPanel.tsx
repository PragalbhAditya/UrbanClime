import { useEffect, useMemo, useState } from 'react'
import type { UtciClass, V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { HourBars, Provenance, Segmented, Table, type MapModuleProps } from '../components/Ui'
import type { RGB, Scale } from '../lib/colors'
import { extent, fmt, hourLabel, people } from '../lib/format'
import { useLoad } from '../lib/useLoad'

/** Heat-side UTCI assessment scale (Bröde et al. 2012), warm-to-cool, colour by class. */
const UTCI_RGB: Record<string, RGB> = {
  'Extreme heat stress': [128, 0, 38], 'Very strong heat stress': [215, 48, 39], 'Strong heat stress': [244, 109, 67],
  'Moderate heat stress': [253, 174, 97], 'No thermal stress': [102, 189, 99], 'Cold stress': [69, 117, 180],
}

/** UTCI (°C) -> index into classes (ordered hottest first); NaN stays NaN (outside UTCI's validity range). */
export function utciClassIndex(u: Float32Array, classes: { min_c: number }[]): Float32Array {
  const out = new Float32Array(u.length)
  for (let i = 0; i < u.length; i++) {
    const v = u[i]
    out[i] = Number.isFinite(v) ? Math.max(0, classes.findIndex(c => v >= c.min_c)) : NaN
  }
  return out
}

type View = 'utci' | 'utci_max' | 'tmrt'

export function ComfortPanel(p: MapModuleProps & { v2: V2 }) {
  const [shade, setShade] = useState(false)
  const [view, setView] = useState<View>('utci')
  const { data, error, loading, reload } = useLoad(() => p.v2.comfort(p.date, p.hour, shade), [p.v2, p.date, p.hour, shade], 200)
  const point = useLoad(p.picked ? () => p.v2.comfortPoint(p.date, p.picked!.at[1], p.picked!.at[0], p.hour) : null, [p.v2, p.date, p.hour, p.picked])

  const layer = useMemo(() => {
    if (!data) return null
    if (view === 'tmrt') {
      const v = data.maps.tmrt, [lo, hi] = extent(v)
      const scale: Scale = { kind: 'temp', min: Math.floor(lo), max: Math.ceil(hi) }
      return { values: v, scale, title: `Mean radiant temperature, ${hourLabel(data.hour)}${shade ? ', in shade' : ', in sun'}` }
    }
    const scale: Scale = { kind: 'seq', min: 0, max: data.classes.length - 1, cats: data.classes.map(c => ({ label: c.name, rgb: UTCI_RGB[c.name] ?? [128, 128, 128] })) }
    return { values: utciClassIndex(data.maps[view], data.classes), scale,
      title: view === 'utci' ? `Heat stress (UTCI), ${hourLabel(data.hour)}${shade ? ', in shade' : ', in sun'}` : `Worst heat stress of the day (daily maximum UTCI)${shade ? ', in shade' : ''}` }
  }, [data, view, shade])
  useEffect(() => { if (layer) p.onLayer({ ...layer, error: 'Modelled, not measured: built from modelled air and surface temperature with reanalysis humidity, wind and radiation.' }) }, [layer])   // eslint-disable-line react-hooks/exhaustive-deps

  const classes: UtciClass[] = data ? (view === 'utci_max' ? data.classes_daily_max : data.classes) : []
  const total = classes.reduce((s, c) => s + c.population, 0) || 1
  return (
    <div className="space-y-5 p-4">
      <p className="text-sm leading-relaxed text-(--ink-2)">
        How hot it feels to a person outdoors. UTCI combines air temperature, humidity, wind and radiation into one felt temperature, then sorts it into heat-stress classes. Click the map for a single spot, in sun and in shade.
      </p>
      <Segmented name="comfort-view" label="Map shows" value={view} onChange={setView}
        options={[['utci', 'Heat stress now'], ['utci_max', 'Daily worst'], ['tmrt', 'Radiant temp.']]} />
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={shade} onChange={e => setShade(e.target.checked)} data-testid="shade" />
        Pedestrian in shade (direct sunlight removed)
      </label>
      {error && <ErrorBox title="Thermal comfort did not load" message={error} onRetry={reload} />}
      {loading && !data && <Loading what="Computing radiant temperature and UTCI for 24 hours…" />}
      {data && <>
        <section aria-labelledby="utci-h">
          <h2 id="utci-h" className="text-sm font-semibold">Residents by heat-stress class {view === 'utci_max' ? '(daily worst)' : `at ${hourLabel(data.hour)}`}</h2>
          <div className="mt-2"><Table testId="utci-table" columns={['Class', 'UTCI', 'Residents', 'Share', 'Under-5 & older']} numeric={[1, 2, 3, 4]}
            rows={classes.filter(c => c.cells).map(c => [
              <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm" style={{ background: `rgb(${(UTCI_RGB[c.name] ?? [128, 128, 128]).join(',')})` }} aria-hidden />{c.name}</span>,
              c.max_c == null ? `≥ ${c.min_c} °C` : c.min_c < -100 ? `< ${c.max_c} °C` : `${c.min_c}–${c.max_c} °C`,
              people(c.population), `${Math.round((c.population / total) * 100)} %`, people(c.vulnerable)])} /></div>
          {data.outside_validity_share > 0 && <p className="mt-1 text-xs text-(--ink-2)">{Math.round(data.outside_validity_share * 100)} % of cells are outside UTCI's validity range at this hour and are left blank, not extrapolated.</p>}
        </section>
        <HourBars values={data.hourly_pop_mean_utci} hour={data.hour} unit="°C" label="Population-weighted mean UTCI" />
        <section aria-labelledby="pt-h" className="rounded-md border border-(--rule) bg-(--panel) p-3 text-sm">
          <h2 id="pt-h" className="font-semibold">Selected spot</h2>
          {!p.picked ? <p className="mt-1 text-(--ink-2)">Click the map to compare sun and shade at one 100 m cell.</p>
            : point.error ? <ErrorBox title="No value for this spot" message={point.error} />
            : !point.data ? <Loading what="Computing…" /> : (
              <div data-testid="comfort-point">
                <p className="mt-1 text-xs text-(--ink-2)">Air {fmt(point.data.ta_c)} °C, surface {fmt(point.data.ts_c)} °C, humidity {fmt(point.data.rh_pct, 0)} %, wind {fmt(point.data.wind10_ms)} m/s at 10 m.</p>
                <Table columns={['', 'Sun', 'Shade']} numeric={[1, 2]} rows={[
                  ['Radiant temp.', `${fmt(point.data.sun.tmrt_c)} °C`, `${fmt(point.data.shade.tmrt_c)} °C`],
                  ['UTCI', `${fmt(point.data.sun.utci_c)} °C`, `${fmt(point.data.shade.utci_c)} °C`],
                  ['Stress', ...[point.data.sun, point.data.shade].map(x => x.utci_category?.replace(/ (heat )?stress$/, '') ?? 'outside range')],
                  ['PET', `${fmt(point.data.sun.pet_c)} °C`, `${fmt(point.data.shade.pet_c)} °C`]]} />
                <p className="mt-1 text-xs text-(--ink-2)">{point.data.note}</p>
              </div>)}
        </section>
        <details className="text-xs text-(--ink-2)"><summary className="cursor-pointer font-semibold text-(--ink)">Method</summary><p className="mt-1">{data.method}</p><p className="mt-1">{data.note}</p></details>
        <Provenance p={data.provenance} />
      </>}
    </div>
  )
}
