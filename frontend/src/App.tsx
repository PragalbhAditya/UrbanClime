import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createBackend } from './backend'
import type { AboutInfo, Bbox, DayFields, GridInfo, Intervention, LatLng, ValidationReport, WhatIfRequest, WhatIfResult, ZoneRow } from './backend/types'
import { Legend } from './components/Legend'
import { MapView } from './components/MapView'
import { PlaceControl } from './components/PlaceControl'
import { ErrorBox, Loading } from './components/States'
import { deltaScale, type Scale } from './lib/colors'
import { download, zonesCsv, zonesFileName } from './lib/exportCsv'
import { mapPng } from './lib/exportPng'
import { hourLabel, isNight } from './lib/format'
import { AboutView } from './views/AboutView'
import { HotspotsPanel } from './views/HotspotsPanel'
import { MapPanel } from './views/MapPanel'
import { ValidationView } from './views/ValidationView'
import { WhatIfPanel, type Saved, type View } from './views/WhatIfPanel'

type Tab = 'map' | 'hotspots' | 'whatif' | 'validation' | 'about'
const TABS: [Tab, string][] = [['map', 'Map'], ['hotspots', 'Hotspots'], ['whatif', 'What-if'], ['validation', 'Validation'], ['about', 'About']]
const STORE_BASE = 'urbanclime.scenarios.v1'
let STORE = STORE_BASE            // per modelled place, set once the grid loads
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const KIND_NAME: Record<Intervention, string> = { trees: 'Trees', park: 'Park', water: 'Water body', cool_roof: 'Cool roofs' }

interface StoredScenario { key: string; name: string; request: WhatIfRequest }
const readStore = (): StoredScenario[] => { try { return JSON.parse(localStorage.getItem(STORE) || '[]') } catch { return [] } }

export default function App() {
  const backend = useMemo(createBackend, [])
  const [grid, setGrid] = useState<GridInfo | null>(null)
  const [gridError, setGridError] = useState<string | null>(null)
  const [date, setDate] = useState<string>('')
  const [day, setDay] = useState<DayFields | null>(null)
  const [dayError, setDayError] = useState<string | null>(null)
  const [hour, setHour] = useState(14)
  const [variable, setVariable] = useState<'ts' | 'ta'>('ts')
  const [opacity, setOpacity] = useState(0.85)
  const [playing, setPlaying] = useState(false)
  const [tab, setTab] = useState<Tab>('map')
  const [cell, setCell] = useState<number | null>(null)
  const [outline, setOutline] = useState<LatLng[] | null>(null)
  const [focus, setFocus] = useState<LatLng[] | null>(null)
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
    if (!grid || !date || !day) return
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
  }, [backend, grid, date, day, hour, by, scenarioForZones, playing])

  const loadReport = useCallback(() => {
    if (!date) return
    setReportError(null)
    backend.validation(date).then(setReport).catch(e => setReportError(msg(e)))
  }, [backend, date])
  useEffect(() => { if (tab === 'validation' && !report) loadReport() }, [tab, report, loadReport])
  const loadAbout = useCallback(() => { setAboutError(null); backend.about().then(setAbout).catch(e => setAboutError(msg(e))) }, [backend])
  useEffect(() => { if (tab === 'about' && !about) loadAbout() }, [tab, about, loadAbout])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && drawing) { setDrawing(false); setVertices([]) } }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawing])

  const activeResult = result && result.request.date === date ? result : null
  const showResult = !!activeResult && tab === 'whatif'
  const base = day ? (variable === 'ts' ? day.ts[hour] : day.ta[hour]) : null
  const delta = showResult ? (variable === 'ts' ? activeResult!.deltaTs : activeResult!.deltaTa) : null
  const dScale = useMemo(() => (delta ? deltaScale(delta) : null), [delta])
  const values = useMemo(() => {
    if (!base) return null
    if (!delta || view === 'before') return base
    if (view === 'delta') return delta[hour]
    return base.map((v, i) => v + delta[hour][i])
  }, [base, delta, view, hour])
  const tempRange = day?.range[variable]
  const scale: Scale = useMemo(() => (delta && view === 'delta' && dScale ? dScale
    : { kind: 'temp', min: tempRange?.[0] ?? 20, max: tempRange?.[1] ?? 45 }), [delta, view, dScale, tempRange])
  const scenarioName = showResult && view !== 'before'
    ? `${activeResult!.request.type}-${Math.round(activeResult!.request.intensity * 100)}pct-${view}` : 'baseline'
  const errorNote = grid ? (variable === 'ta' ? grid.uncertainty.ta : isNight(hour) ? grid.uncertainty.tsNight : grid.uncertainty.tsDay) : ''
  const layerTitle = `${scale.kind === 'delta' ? 'Change in ' : ''}${variable === 'ts' ? 'surface temperature' : 'air temperature (2 m)'}, °C, ${hourLabel(hour)} ${grid?.tz ?? ''}`
  const cellValues = cell != null && day ? {
    ts: day.ts[hour][cell] + (showResult ? activeResult!.deltaTs[hour][cell] : 0),
    ta: day.ta[hour][cell] + (showResult ? activeResult!.deltaTa[hour][cell] : 0),
  } : null

  async function exportPng() {
    if (!grid || !values) return
    setExporting(true)
    try {
      const title = `UrbanClime — ${layerTitle.charAt(0).toUpperCase()}${layerTitle.slice(1)}`
      const { blob, name } = await mapPng({ grid, values, scale, title, date, hour, scenario: scenarioName, errorNote, night: isNight(hour) })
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
  function removeScenario(key: string) {
    localStorage.setItem(STORE, JSON.stringify(readStore().filter(s => s.key !== key)))
    setSaved(s => s.filter(x => x.key !== key))
    setCompare(([a, b]) => [a === key ? null : a, b === key ? null : b])
  }

  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  function onTabKey(e: React.KeyboardEvent, i: number) {
    const next = e.key === 'ArrowRight' ? (i + 1) % TABS.length : e.key === 'ArrowLeft' ? (i + TABS.length - 1) % TABS.length : null
    if (next == null) return
    e.preventDefault()
    setTab(TABS[next][0])
    tabRefs.current[next]?.focus()
  }

  if (gridError) return <div className="p-6"><ErrorBox title="UrbanClime could not start" message={gridError} onRetry={loadGrid} /></div>
  if (!grid) return <div className="p-6"><Loading what="Loading the 100 m grid…" /></div>

  const synthetic = grid.dataSource === 'synthetic'
  const fullWidth = tab === 'validation' || tab === 'about'
  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-[#D5D9E0] bg-white px-4 py-2.5">
        <div className="mr-auto">
          <p className="text-lg font-semibold leading-tight">UrbanClime</p>
          <p className="text-xs text-[#3D4456]">Urban heat at 100 m, hour by hour, for {grid.placeName}</p>
        </div>
        <span role="status" data-testid="data-badge" title={grid.sourceLabel}
          className={`rounded-full px-3 py-1 text-sm font-semibold ${synthetic ? 'bg-[#FFF1CC] text-[#7A4E00] ring-1 ring-[#E0B85C]' : 'bg-[#E3F1E6] text-[#1E5631] ring-1 ring-[#8CC49B]'}`}>
          {synthetic ? 'Synthetic data' : 'Real data'}
        </span>
        <label className="text-sm">
          <span className="mr-2 font-semibold">Day</span>
          <select value={date} onChange={e => { setDate(e.target.value); setReport(null) }} className="max-w-[22rem] rounded border border-[#D5D9E0] bg-white px-2 py-1" data-testid="date-select">
            {grid.days.map(d => <option key={d.date} value={d.date}>{d.date}: {d.label}</option>)}
          </select>
        </label>
      </header>
      {synthetic && (
        <p className="bg-[#FFF8E1] px-4 py-1 text-xs text-[#5C3B00]">
          {grid.sourceLabel}. The city, its weather and every number shown are generated for demonstration and are not results for Patna.
        </p>
      )}
      <nav role="tablist" aria-label="Views" className="flex gap-1 overflow-x-auto border-b border-[#D5D9E0] bg-white px-3">
        {TABS.map(([t, label], i) => (
          <button key={t} role="tab" id={`tab-${t}`} aria-selected={tab === t} aria-controls={`panel-${t}`} tabIndex={tab === t ? 0 : -1}
            ref={el => { tabRefs.current[i] = el }} onKeyDown={e => onTabKey(e, i)} onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t ? 'border-[#2F6690] font-semibold text-[#1F2433]' : 'border-transparent text-[#3D4456] hover:text-[#1F2433]'}`}>
            {label}
          </button>
        ))}
      </nav>
      <main className={`min-h-0 flex-1 ${fullWidth ? 'overflow-auto' : 'flex flex-col lg:flex-row'}`}>
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}
          className={fullWidth ? '' : 'order-2 max-h-[45vh] overflow-auto border-t border-[#D5D9E0] bg-[#F6F7F9] lg:order-1 lg:max-h-none lg:w-[400px] lg:shrink-0 lg:border-r lg:border-t-0'}>
          {tab === 'map' && (
            <MapPanel grid={grid} variable={variable} setVariable={setVariable} hour={hour} setHour={setHour} playing={playing} setPlaying={setPlaying}
              opacity={opacity} setOpacity={setOpacity} cell={cell} cellValues={cellValues} onExportPng={exportPng} exporting={exporting} />
          )}
          {tab === 'hotspots' && (
            <HotspotsPanel rows={zones} loading={zonesLoading} error={zonesError} by={by} setBy={setBy} hour={hour} tz={grid.tz} selected={selectedZone}
              onSelect={z => { setSelectedZone(z.zoneId); setOutline(z.polygon); setFocus(z.polygon) }} onExport={exportCsv}
              scenarioAvailable={!!activeResult} useScenario={useScenario} setUseScenario={setUseScenario}
              riskFormula="Risk = 100 × t × √p: t is the zone’s normalised mean surface temperature, p its exposed population relative to the largest zone." />
          )}
          {tab === 'whatif' && (
            <WhatIfPanel grid={grid} kind={kind} setKind={setKind} intensity={intensity} setIntensity={setIntensity}
              drawing={drawing} vertices={vertices} shape={shape}
              startDrawing={() => { setDrawing(true); setVertices([]); setShape(null) }}
              finish={() => { if (vertices.length >= 3) { setShape(vertices); setDrawing(false) } }}
              undo={() => setVertices(v => v.slice(0, -1))} cancel={() => { setDrawing(false); setVertices([]) }}
              run={runWhatIf} running={running} error={wiError} result={activeResult} view={view} setView={setView}
              variable={variable} save={saveScenario} saved={saved} remove={removeScenario} compare={compare} setCompare={setCompare} hour={hour} />
          )}
          {tab === 'validation' && (
            <ValidationView report={report} loading={!report && !reportError} error={reportError} retry={loadReport}
              onUpload={(file, text) => backend.uploadLoggers(file, text, date)} />
          )}
          {tab === 'about' && <AboutView about={about} grid={grid} error={aboutError} retry={loadAbout} />}
        </div>
        <div className={fullWidth ? 'hidden' : 'relative order-1 min-h-[320px] flex-1 lg:order-2'}>
          {dayError && <div className="absolute inset-x-0 top-0 z-[1000]"><ErrorBox title="Could not load this day" message={dayError} onRetry={loadDay} /></div>}
          {!day && !dayError && <div className="absolute left-1/2 top-3 z-[1000] -translate-x-1/2 rounded-md bg-white shadow"><Loading what="Loading 24 hourly maps…" /></div>}
          <MapView grid={grid} values={values} scale={scale} opacity={opacity}
            onCellClick={c => { setCell(c); if (tab !== 'map' && tab !== 'whatif') setTab('map') }}
            drawing={drawing} vertices={vertices} onAddVertex={p => setVertices(v => [...v, p])}
            shape={tab === 'whatif' ? shape ?? activeResult?.request.polygon ?? null : null}
            outline={tab === 'hotspots' ? outline : null} focus={focus} onView={b => { viewBox.current = b }}>
            <div className="pointer-events-none absolute left-14 top-3 z-[500] flex flex-col gap-1">
              <span className={`w-fit rounded px-2 py-0.5 text-xs font-semibold shadow-sm ${synthetic ? 'bg-[#FFF1CC] text-[#7A4E00]' : 'bg-white text-[#1E5631]'}`}>
                {synthetic ? 'Synthetic data' : 'Real data'}
              </span>
              {isNight(hour)
                ? <span className="w-fit rounded bg-[#1F2433] px-2 py-0.5 text-xs text-white" data-testid="night-note">Modelled, not satellite-observed</span>
                : <span className="w-fit rounded bg-white/90 px-2 py-0.5 text-xs text-[#3D4456]">Landsat passes ≈{grid.overpassIst} {grid.tz}; other hours are modelled</span>}
              {drawing && <span className="w-fit rounded bg-[#2F6690] px-2 py-0.5 text-xs text-white">Click to add corners, then Finish</span>}
            </div>
            <PlaceControl backend={backend} grid={grid} view={() => viewBox.current} />
            <div className="absolute bottom-6 left-3 z-[500]">
              <Legend scale={scale} title={layerTitle.charAt(0).toUpperCase() + layerTitle.slice(1)} error={errorNote} />
            </div>
            {tab !== 'map' && (
              <div className="absolute bottom-6 right-3 z-[500] w-64 rounded-md bg-white/95 p-2 shadow-sm ring-1 ring-[#D5D9E0]">
                <label htmlFor="hour-mini" className="flex justify-between text-xs font-semibold"><span>Hour</span><span className="tabular-nums">{hourLabel(hour)} {grid.tz}</span></label>
                <input id="hour-mini" type="range" min={0} max={23} value={hour} onChange={e => { setPlaying(false); setHour(Number(e.target.value)) }}
                  className="w-full" aria-valuetext={`${hourLabel(hour)} ${grid.tz}`} />
              </div>
            )}
          </MapView>
        </div>
      </main>
    </div>
  )
}
