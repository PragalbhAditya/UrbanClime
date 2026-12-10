import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createBackend } from './backend'
import type { AboutInfo, Bbox, DayFields, GridInfo, Intervention, LatLng, ValidationReport, WhatIfRequest, WhatIfResult, ZoneRow } from './backend/types'
import { createV2 } from './backend/v2'
import { Legend } from './components/Legend'
import { MapView } from './components/MapView'
import { PlaceControl } from './components/PlaceControl'
import { ErrorBox, Loading } from './components/States'
import { NeedsServer, type Layer } from './components/Ui'
import { deltaScale, type Scale } from './lib/colors'
import { download, zonesCsv, zonesFileName } from './lib/exportCsv'
import { mapPng } from './lib/exportPng'
import { hourLabel, isNight } from './lib/format'
import { msg } from './lib/useLoad'
import { AssistantView } from './views/AssistantView'
import { ComfortPanel } from './views/ComfortPanel'
import { DataView } from './views/DataView'
import { ForecastPanel } from './views/ForecastPanel'
import { HotspotsPanel } from './views/HotspotsPanel'
import { HviPanel } from './views/HviPanel'
import { LabExtras } from './views/LabView'
import { contextLayer, isServerContext, MapPanel, serverContextLayer, type Context } from './views/MapPanel'
import { OptimizerPanel } from './views/OptimizerPanel'
import { OverviewView } from './views/OverviewView'
import { ReportView } from './views/ReportView'
import { SettingsView } from './views/SettingsView'
import { ValidationView } from './views/ValidationView'
import { WhatIfPanel, type Saved, type View } from './views/WhatIfPanel'

type Module = 'overview' | 'atlas' | 'hvi' | 'comfort' | 'forecast' | 'planner' | 'optimizer' | 'validation' | 'data' | 'assistant' | 'reports' | 'settings'
/** Grouped by what a planner is doing: looking at heat, planning cooling, checking the evidence, asking and sharing. */
const GROUPS: [string, [Module, string][]][] = [
  ['See the heat', [['overview', 'Overview'], ['atlas', 'Heat Atlas'], ['hvi', 'Heat Vulnerability'], ['comfort', 'Thermal Comfort'], ['forecast', 'Heat Forecast']]],
  ['Plan cooling', [['planner', 'Cooling Planner'], ['optimizer', 'Budget Optimizer']]],
  ['Check the evidence', [['validation', 'Validation Lab'], ['data', 'Data Explorer']]],
  ['Ask and share', [['assistant', 'AI Intelligence'], ['reports', 'Reports'], ['settings', 'Settings']]],
]
const NAME = Object.fromEntries(GROUPS.flatMap(([, m]) => m)) as Record<Module, string>
const MAP_MODULES: Module[] = ['atlas', 'hvi', 'comfort', 'forecast', 'planner', 'optimizer']
const LAYER_MODULES: Module[] = ['hvi', 'comfort', 'forecast', 'optimizer']     // draw their own raster (server)
const fromHash = (): Module => { const m = location.hash.replace(/^#\/?/, '') as Module; return m in NAME ? m : 'overview' }

const STORE_BASE = 'urbanclime.scenarios.v1'
let STORE = STORE_BASE            // per modelled place, set once the grid loads
const KIND_NAME: Record<Intervention, string> = {
  trees: 'Trees', park: 'Park', water: 'Water body', cool_roof: 'Cool roofs', green_roof: 'Green roofs', depave: 'Depaving', greening: 'Greening',
}

interface StoredScenario { key: string; name: string; request: WhatIfRequest }
const readStore = (): StoredScenario[] => { try { return JSON.parse(localStorage.getItem(STORE) || '[]') } catch { return [] } }

export default function App() {
  const backend = useMemo(createBackend, [])
  const v2 = useMemo(createV2, [])
  const [module, setModuleState] = useState<Module>(fromHash)
  const [grid, setGrid] = useState<GridInfo | null>(null)
  const [gridError, setGridError] = useState<string | null>(null)
  const [date, setDate] = useState<string>('')
  const [day, setDay] = useState<DayFields | null>(null)
  const [dayError, setDayError] = useState<string | null>(null)
  const [hour, setHour] = useState(14)
  const [variable, setVariable] = useState<'ts' | 'ta'>('ts')
  const [context, setContext] = useState<Context>('')
  const [srvCtx, setSrvCtx] = useState<{ layer: Layer | null; error: string | null }>({ layer: null, error: null })
  const [cmpDate, setCmpDate] = useState('')
  const [cmpDay, setCmpDay] = useState<DayFields | null>(null)
  const [opacity, setOpacity] = useState(0.85)
  const [playing, setPlaying] = useState(false)
  const [cell, setCell] = useState<number | null>(null)
  const [picked, setPicked] = useState<{ cell: number; at: LatLng } | null>(null)
  const [outline, setOutline] = useState<LatLng[] | null>(null)
  const [focus, setFocus] = useState<LatLng[] | null>(null)
  const [modLayer, setModLayer] = useState<Layer | null>(null)
  const [exporting, setExporting] = useState(false)
  const [by, setBy] = useState<'temperature' | 'risk'>('temperature')
  const [zones, setZones] = useState<ZoneRow[] | null>(null)
  const [zonesLoading, setZonesLoading] = useState(false)
  const [zonesError, setZonesError] = useState<string | null>(null)
  const [selectedZone, setSelectedZone] = useState<string | null>(null)
  const [useScenario, setUseScenario] = useState(false)
  const [kind, setKind] = useState<Intervention>('trees')
  const [intensity, setIntensity] = useState(0.4)
  const [drawing, setDrawing] = useState(false)
  const [vertices, setVertices] = useState<LatLng[]>([])
  const [shape, setShape] = useState<LatLng[] | null>(null)
  const [running, setRunning] = useState(false)
  const [wiError, setWiError] = useState<string | null>(null)
  const [result, setResult] = useState<WhatIfResult | null>(null)
  const [view, setView] = useState<View>('delta')
  const [saved, setSaved] = useState<Saved[]>([])
  const [compare, setCompare] = useState<[string | null, string | null]>([null, null])
  const [report, setReport] = useState<ValidationReport | null>(null)
  const [reportError, setReportError] = useState<string | null>(null)
  const [about, setAbout] = useState<AboutInfo | null>(null)
  const [aboutError, setAboutError] = useState<string | null>(null)
  const viewBox = useRef<Bbox | null>(null)

  // Modules are addressable (#/hvi): links can be shared and the back button works.
  const setModule = useCallback((m: Module) => {
    setModuleState(m); setModLayer(null); setOutline(null); setPicked(null)
    if (location.hash !== `#/${m}`) history.pushState(null, '', `#/${m}`)
  }, [])
  useEffect(() => {
    const on = () => { setModuleState(fromHash()); setModLayer(null); setOutline(null) }
    window.addEventListener('popstate', on)
    return () => window.removeEventListener('popstate', on)
  }, [])

  const loadGrid = useCallback(() => {
    setGridError(null)
    backend.load().then(g => { STORE = g.place ? `${STORE_BASE}.${g.place.id}` : STORE_BASE; setGrid(g); setDate(d => d || g.days[0]?.date || '') }).catch(e => setGridError(msg(e)))
  }, [backend])
  useEffect(loadGrid, [loadGrid])

  const loadDay = useCallback(() => {
    if (!date) return
    setDay(null)
    setDayError(null)
    backend.day(date).then(setDay).catch(e => setDayError(msg(e)))
  }, [backend, date])
  useEffect(loadDay, [loadDay])

  // Atlas: server-side context layers (HVI, uncertainty) and the day to compare with.
  useEffect(() => {
    setSrvCtx({ layer: null, error: null })
    if (!v2 || !date || module !== 'atlas' || !isServerContext(context)) return
    let live = true
    serverContextLayer(v2, date, context).then(layer => { if (live) setSrvCtx({ layer, error: null }) })
      .catch(e => { if (live) setSrvCtx({ layer: null, error: msg(e) }) })
    return () => { live = false }
  }, [v2, date, module, context])
  useEffect(() => {
    setCmpDay(null)
    if (!cmpDate || cmpDate === date) return
    let live = true
    backend.day(cmpDate).then(d => { if (live) setCmpDay(d) }).catch(e => { if (live) setDayError(`Comparison day ${cmpDate}: ${msg(e)}`) })
    return () => { live = false }
  }, [backend, cmpDate, date])

  // Play the day: hours advance from arrays already in memory, no network call per tick.
  useEffect(() => {
    if (!playing) return
    const t = setInterval(() => setHour(h => (h + 1) % 24), 700)
    return () => clearInterval(t)
  }, [playing])

  // Saved scenarios: the requests live in localStorage and are recomputed on load.
  useEffect(() => {
    if (!grid) return
    const stored = readStore()
    setSaved(stored.map(s => ({ key: s.key, name: s.name, result: null, error: null })))
    stored.reduce((p, s) => p.then(() => backend.runWhatIf(s.request)
      .then(r => setSaved(cur => cur.map(c => (c.key === s.key ? { ...c, result: r } : c))))
      .catch(e => setSaved(cur => cur.map(c => (c.key === s.key ? { ...c, error: msg(e) } : c))))), Promise.resolve())
  }, [grid, backend])

  const scenarioForZones = useScenario && result && result.request.date === date ? result : null
  useEffect(() => {
    if (!grid || !date || !day || module !== 'atlas') return
    let live = true
    setZonesLoading(true)
    setZonesError(null)
    const t = setTimeout(() => {
      backend.hotspots({ date, hour, by, n: 20, scenario: scenarioForZones })
        .then(z => { if (live) setZones(z) })
        .catch(e => { if (live) setZonesError(msg(e)) })
        .finally(() => { if (live) setZonesLoading(false) })
    }, playing ? 400 : 120)
    return () => { live = false; clearTimeout(t) }
  }, [backend, grid, date, day, hour, by, scenarioForZones, playing, module])

  const loadReport = useCallback(() => {
    if (!date) return
    setReportError(null)
    backend.validation(date).then(setReport).catch(e => setReportError(msg(e)))
  }, [backend, date])
  useEffect(() => { if (module === 'validation' && !report) loadReport() }, [module, report, loadReport])
  const loadAbout = useCallback(() => { setAboutError(null); backend.about().then(setAbout).catch(e => setAboutError(msg(e))) }, [backend])
  useEffect(() => { if (module === 'data' && !about) loadAbout() }, [module, about, loadAbout])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && drawing) { setDrawing(false); setVertices([]) } }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawing])

  const activeResult = result && result.request.date === date ? result : null
  const showResult = !!activeResult && module === 'planner'
  const base = day ? (variable === 'ts' ? day.ts[hour] : day.ta[hour]) : null
  const delta = showResult ? (variable === 'ts' ? activeResult!.deltaTs : activeResult!.deltaTa) : null
  const dScale = useMemo(() => (delta ? deltaScale(delta) : null), [delta])
  const cmp = module === 'atlas' && cmpDay && cmpDate === cmpDay.date && !delta ? (variable === 'ts' ? cmpDay.ts[hour] : cmpDay.ta[hour]) : null
  const baseValues = useMemo(() => {
    if (!base) return null
    if (cmp) return base.map((v, i) => v - cmp[i])
    if (!delta || view === 'before') return base
    if (view === 'delta') return delta[hour]
    return base.map((v, i) => v + delta[hour][i])
  }, [base, cmp, delta, view, hour])
  const tempRange = day?.range[variable]
  const baseScale: Scale = useMemo(() => (cmp && baseValues ? { ...deltaScale([baseValues]), note: `Blue: ${date} was cooler than ${cmpDate}. Red: warmer.` } : delta && view === 'delta' && dScale ? dScale
    : { kind: 'temp', min: tempRange?.[0] ?? 20, max: tempRange?.[1] ?? 45 }), [cmp, baseValues, delta, view, dScale, tempRange, date, cmpDate])
  const scenarioName = cmp ? `minus-${cmpDate}` : showResult && view !== 'before'
    ? `${activeResult!.request.type}-${Math.round(activeResult!.request.intensity * 100)}pct-${view}` : 'baseline'
  const baseError = cmp ? 'Difference of two modelled days; each day carries the error stated for its own map.'
    : grid ? (variable === 'ta' ? grid.uncertainty.ta : isNight(hour) ? grid.uncertainty.tsNight : grid.uncertainty.tsDay) : ''
  const varName = variable === 'ts' ? 'surface temperature' : 'air temperature (2 m)'
  const layerTitle = cmp ? `difference in ${varName}, ${date} minus ${cmpDate}, °C, ${hourLabel(hour)} ${grid?.tz ?? ''}`
    : `${baseScale.kind === 'delta' ? 'Change in ' : ''}${varName}, °C, ${hourLabel(hour)} ${grid?.tz ?? ''}`
  const ctxLayer = useMemo(() => (grid && context && !isServerContext(context) ? contextLayer(grid, context) : null), [grid, context])
  const own = module === 'atlas' && context ? ctxLayer ?? srvCtx.layer
    : LAYER_MODULES.includes(module) && v2 ? modLayer : null     // a v2 module's raster replaces the base map
  const values = own ? own.values : baseValues
  const scale = own ? own.scale : baseScale
  const legendTitle = own ? own.title : layerTitle.charAt(0).toUpperCase() + layerTitle.slice(1)
  const errorNote = own ? own.error : baseError
  const cellValues = cell != null && day ? {
    ts: day.ts[hour][cell] + (showResult ? activeResult!.deltaTs[hour][cell] : 0),
    ta: day.ta[hour][cell] + (showResult ? activeResult!.deltaTa[hour][cell] : 0),
  } : null

  async function exportPng() {
    if (!grid || !baseValues) return
    setExporting(true)
    try {
      const title = `UrbanClime — ${layerTitle.charAt(0).toUpperCase()}${layerTitle.slice(1)}`
      const { blob, name } = await mapPng({ grid, values: baseValues, scale: baseScale, title, date, hour, scenario: scenarioName, errorNote: baseError, night: isNight(hour) })
      download(blob, name)
    } finally { setExporting(false) }
  }

  function exportCsv() {
    if (!grid || !zones) return
    const scen = scenarioForZones ? `${scenarioForZones.request.type}-${Math.round(scenarioForZones.request.intensity * 100)}pct` : 'baseline'
    download(new Blob([zonesCsv(zones, date, hour, scen, grid.dataSource)], { type: 'text/csv' }), zonesFileName(date, hour, scen, grid.dataSource))
  }

  async function runWhatIf() {
    if (!shape) return
    setRunning(true)
    setWiError(null)
    try {
      const r = await backend.runWhatIf({ date, type: kind, intensity, polygon: shape })
      setResult(r)
      setView('delta')
      setHour(r.peakHour)
    } catch (e) { setWiError(msg(e)) } finally { setRunning(false) }
  }

  function saveScenario() {
    if (!activeResult) return
    const key = `${Date.now()}`
    const name = `${KIND_NAME[activeResult.request.type]} ${Math.round(activeResult.request.intensity * 100)} %, ${activeResult.areaKm2.toFixed(2)} km²`
    localStorage.setItem(STORE, JSON.stringify([...readStore(), { key, name, request: activeResult.request }]))
    setSaved(s => [...s, { key, name, result: activeResult, error: null }])
  }
  function renameScenario(key: string, name: string) {
    localStorage.setItem(STORE, JSON.stringify(readStore().map(s => s.key === key ? { ...s, name } : s)))
    setSaved(s => s.map(x => x.key === key ? { ...x, name } : x))
  }
  function removeScenario(key: string) {
    localStorage.setItem(STORE, JSON.stringify(readStore().filter(s => s.key !== key)))
    setSaved(s => s.filter(x => x.key !== key))
    setCompare(([a, b]) => [a === key ? null : a, b === key ? null : b])
  }

  if (gridError) return <div className="p-6"><ErrorBox title="UrbanClime could not start" message={gridError} onRetry={loadGrid} /></div>
  if (!grid) return <div className="p-6"><Loading what="Loading the 100 m grid…" /></div>

  const synthetic = grid.dataSource === 'synthetic'
  const split = showResult && view === 'split'
  const onMap = MAP_MODULES.includes(module)
  const mapProps = {
    grid, date, hour, setHour, onLayer: setModLayer, picked,
    onZone: (ring: LatLng[] | null, fly?: boolean) => { setOutline(ring); if (ring && fly) setFocus(ring) },
  }
  const badge = (
    <span role="status" data-testid="data-badge" title={grid.sourceLabel}
      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${synthetic ? 'bg-(--warn-bg) text-(--warn-ink) ring-(--warn-rule)' : 'bg-(--ok-bg) text-(--ok-ink) ring-(--ok-rule)'}`}>
      {synthetic ? 'Synthetic data' : 'Real data'}
    </span>
  )
  return (
    <div className="flex h-full">
      <aside className="uc-noprint hidden w-56 shrink-0 flex-col border-r border-(--rule) bg-(--sunken) lg:flex">
        <div className="px-4 pb-3 pt-4">
          <p className="text-[19px] font-bold leading-none tracking-tight">Urban<span className="font-normal">Clime</span></p>
          <p className="mt-1.5 text-xs leading-snug text-(--ink-2)">Heat at street scale, {grid.placeName}</p>
        </div>
        <nav aria-label="Modules" className="uc-nav min-h-0 flex-1 space-y-4 overflow-y-auto px-2 pb-4">
          {GROUPS.map(([group, mods]) => (
            <div key={group}>
              <p className="px-2.5 pb-1 text-xs text-(--ink-3)">{group}</p>
              <ul>{mods.map(([m, label]) => (
                <li key={m}><button aria-current={module === m ? 'page' : undefined} onClick={() => setModule(m)}>{label}</button></li>
              ))}</ul>
            </div>
          ))}
        </nav>
        <div className="border-t border-(--rule) px-4 py-3 text-xs text-(--ink-2)">
          <p>{v2 ? 'Server' : 'In-browser demo'}, run <span className="font-mono">{grid.runId.slice(0, 8)}</span></p>
          <p className="mt-0.5">{grid.cellSizeM} m grid, {grid.ny * grid.nx >= 1e4 ? `${Math.round((grid.ny * grid.nx) / 1e3)}k` : grid.ny * grid.nx} cells</p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="uc-noprint flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-(--rule) bg-(--paper) px-4 py-2">
          <label className="lg:hidden">
            <span className="sr-only">Module</span>
            <select value={module} onChange={e => setModule(e.target.value as Module)} className="rounded border border-(--rule) px-2 py-1 text-sm font-semibold">
              {GROUPS.map(([g, mods]) => <optgroup key={g} label={g}>{mods.map(([m, l]) => <option key={m} value={m}>{l}</option>)}</optgroup>)}
            </select>
          </label>
          <h1 className="mr-auto hidden text-base font-semibold lg:block">{NAME[module]}</h1>
          {badge}
          <label className="text-sm">
            <span className="mr-2 text-(--ink-2)">Day</span>
            <select value={date} onChange={e => { setDate(e.target.value); setReport(null) }} className="max-w-[20rem] rounded border border-(--rule) px-2 py-1" data-testid="date-select">
              {grid.days.map(d => <option key={d.date} value={d.date}>{d.date}: {d.label}</option>)}
            </select>
          </label>
        </header>
        {synthetic && (
          <p className="uc-noprint border-b border-(--warn-rule) bg-(--warn-bg) px-4 py-1 text-xs text-(--warn-ink)">
            {grid.sourceLabel}. The city, its weather and every number shown are generated for demonstration and are not results for Patna.
          </p>
        )}

        <main className={`min-h-0 flex-1 ${onMap ? 'flex flex-col lg:flex-row' : 'overflow-auto uc-print-page'}`}>
          <div id={`panel-${module}`} aria-label={NAME[module]} role="region"
            className={onMap ? 'order-2 max-h-[45vh] overflow-auto border-t border-(--rule) bg-(--paper) lg:order-1 lg:max-h-none lg:w-[400px] lg:shrink-0 lg:border-r lg:border-t-0' : ''}>
            {module === 'overview' && <OverviewView backend={backend} v2={v2} grid={grid} date={date} day={day} go={m => setModule(m as Module)} />}
            {module === 'atlas' && <>
              <MapPanel grid={grid} variable={variable} setVariable={setVariable} hour={hour} setHour={setHour} playing={playing} setPlaying={setPlaying}
                opacity={opacity} setOpacity={setOpacity} cell={cell} cellValues={cellValues} onExportPng={exportPng} exporting={exporting} context={context} setContext={setContext}
                v2={v2} contextError={srvCtx.error} cmpDate={cmpDate} setCmpDate={setCmpDate} date={date} />
              <div className="border-t border-(--rule)">
                <h2 className="px-4 pt-4 text-sm font-semibold">Hotspots</h2>
                <HotspotsPanel rows={zones} loading={zonesLoading} error={zonesError} by={by} setBy={setBy} hour={hour} tz={grid.tz} selected={selectedZone}
                  onSelect={z => { setSelectedZone(z.zoneId); setOutline(z.polygon); setFocus(z.polygon) }} onExport={exportCsv}
                  scenarioAvailable={!!activeResult} useScenario={useScenario} setUseScenario={setUseScenario}
                  riskFormula="Risk = 100 × t × √p: t is the zone’s normalised mean surface temperature, p its exposed population relative to the largest zone." />
              </div>
            </>}
            {module === 'planner' && (
              <WhatIfPanel grid={grid} kind={kind} setKind={setKind} intensity={intensity} setIntensity={setIntensity}
                drawing={drawing} vertices={vertices} shape={shape} allKinds={!!v2} exportUrl={v2 && activeResult ? v2.scenarioExportUrl(activeResult.id) : null}
                startDrawing={() => { setDrawing(true); setVertices([]); setShape(null) }}
                finish={() => { if (vertices.length >= 3) { setShape(vertices); setDrawing(false) } }}
                undo={() => setVertices(v => v.slice(0, -1))} cancel={() => { setDrawing(false); setVertices([]) }}
                run={runWhatIf} running={running} error={wiError} result={activeResult} view={view} setView={setView}
                variable={variable} save={saveScenario} saved={saved} rename={renameScenario} remove={removeScenario} compare={compare} setCompare={setCompare} hour={hour} />
            )}
            {LAYER_MODULES.includes(module) && !v2 && <div className="p-4"><NeedsServer what={NAME[module]} /></div>}
            {module === 'hvi' && v2 && <HviPanel v2={v2} {...mapProps} />}
            {module === 'comfort' && v2 && <ComfortPanel v2={v2} {...mapProps} />}
            {module === 'forecast' && v2 && <ForecastPanel v2={v2} {...mapProps} synthetic={synthetic} isPlace={!!grid.place} />}
            {module === 'optimizer' && v2 && <OptimizerPanel v2={v2} {...mapProps} />}
            {module === 'validation' && <>
              <ValidationView report={report} loading={!report && !reportError} error={reportError} retry={loadReport}
                onUpload={(file, text) => backend.uploadLoggers(file, text, date)} />
              {v2 ? <LabExtras v2={v2} grid={grid} date={date} /> : <div className="mx-auto max-w-5xl px-4 pb-6"><NeedsServer what="The error map, model ablation, baselines and uncertainty maps" /></div>}
            </>}
            {module === 'data' && <DataView v2={v2} grid={grid} about={about} aboutError={aboutError} retryAbout={loadAbout} />}
            {module === 'assistant' && <AssistantView v2={v2} date={date} />}
            {module === 'reports' && <ReportView v2={v2} date={date} />}
            {module === 'settings' && <SettingsView grid={grid} v2={v2} savedCount={saved.length} clearSaved={() => { localStorage.removeItem(STORE); setSaved([]); setCompare([null, null]) }} />}
          </div>
          <div className={onMap ? 'relative order-1 flex min-h-[320px] flex-1 lg:order-2' : 'hidden'}>
            {dayError && <div className="absolute inset-x-0 top-0 z-[1000]"><ErrorBox title="Could not load this day" message={dayError} onRetry={loadDay} /></div>}
            {!day && !dayError && <div className="absolute left-1/2 top-3 z-[1000] -translate-x-1/2 rounded-md bg-(--panel) shadow"><Loading what="Loading 24 hourly maps…" /></div>}
            {split && base && (
              <div className="relative min-w-0 flex-1 border-r-2 border-(--river)" data-testid="map-before">
                <MapView grid={grid} values={base} scale={baseScale} opacity={opacity} drawing={false} vertices={[]} onAddVertex={() => {}}
                  shape={activeResult!.request.polygon} outline={null} focus={null} sync>
                  <span className="pointer-events-none absolute right-3 top-3 z-[500] rounded bg-(--panel) px-2 py-0.5 text-xs font-semibold shadow-sm">Before</span>
                </MapView>
              </div>
            )}
            <div className="relative min-w-0 flex-1">
            <MapView grid={grid} values={values} scale={scale} opacity={opacity} sync={split}
              onCellClick={(c, at) => { setCell(c); setPicked({ cell: c, at }) }}
              drawing={drawing} vertices={vertices} onAddVertex={p => setVertices(v => [...v, p])}
              shape={module === 'planner' ? shape ?? activeResult?.request.polygon ?? null : null}
              outline={outline} focus={focus} onView={b => { viewBox.current = b }}>
              <div className="pointer-events-none absolute left-14 top-3 z-[500] flex flex-col gap-1">
                <span className={`w-fit rounded px-2 py-0.5 text-xs font-semibold shadow-sm ${synthetic ? 'bg-(--warn-bg) text-(--warn-ink)' : 'bg-(--panel) text-(--ok-ink)'}`}>
                  {synthetic ? 'Synthetic data' : 'Real data'}
                </span>
                {!own && (isNight(hour)
                  ? <span className="w-fit rounded bg-(--night) px-2 py-0.5 text-xs text-white" data-testid="night-note">Modelled, not satellite-observed</span>
                  : <span className="w-fit rounded bg-(--panel)/90 px-2 py-0.5 text-xs text-(--ink-2)">Landsat passes ≈{grid.overpassIst} {grid.tz}; other hours are modelled</span>)}
                {own && <span className="w-fit rounded bg-(--panel)/90 px-2 py-0.5 text-xs text-(--ink-2)">Modelled layer</span>}
                {drawing && <span className="w-fit rounded bg-(--river) px-2 py-0.5 text-xs text-(--river-ink)">Click to add corners, then Finish</span>}
              </div>
              {module === 'atlas' && <PlaceControl backend={backend} grid={grid} view={() => viewBox.current} />}
              <div className="absolute bottom-6 left-3 z-[500]">
                <Legend scale={scale} title={legendTitle} error={errorNote} />
              </div>
              {(module === 'planner' || module === 'comfort') && (
                <div className="absolute bottom-6 right-3 z-[500] w-64 rounded-md bg-(--panel)/95 p-2 shadow-sm ring-1 ring-(--rule)">
                  <label htmlFor="hour-mini" className="flex justify-between text-xs font-semibold"><span>Hour</span><span className="tabular-nums">{hourLabel(hour)} {grid.tz}</span></label>
                  <input id="hour-mini" type="range" min={0} max={23} value={hour} onChange={e => { setPlaying(false); setHour(Number(e.target.value)) }}
                    className="w-full" aria-valuetext={`${hourLabel(hour)} ${grid.tz}`} />
                </div>
              )}
              {split && <span className="pointer-events-none absolute right-3 top-3 z-[500] rounded bg-(--panel) px-2 py-0.5 text-xs font-semibold shadow-sm">After</span>}
            </MapView>
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}
