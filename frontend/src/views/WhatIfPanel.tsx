import { useEffect, useRef } from 'react'
import type { GridInfo, Intervention, LatLng, WhatIfResult } from '../backend/types'
import { deltaScale } from '../lib/colors'
import { areaKm2 } from '../lib/geo'
import { fmt, hourLabel, people, signed } from '../lib/format'
import { paint } from '../lib/render'
import { ErrorBox, Loading } from '../components/States'
import { money } from '../components/Ui'

export type View = 'before' | 'after' | 'delta' | 'split'
export interface Saved { key: string; name: string; result: WhatIfResult | null; error: string | null }

const KINDS: [Intervention, string, string][] = [
  ['trees', 'Plant trees', 'Street and yard trees over paving, grass and bare ground'],
  ['park', 'Create a park', 'Half trees, half irrigated grass; replaces roofs and paving'],
  ['water', 'Add a water body', 'A pond or tank on part of the land'],
  ['cool_roof', 'Cool roofs', 'Reflective coating on existing roofs'],
]
/** Server-only measures (the in-browser model implements the first four). */
const SERVER_KINDS: [Intervention, string, string][] = [
  ['green_roof', 'Green roofs', 'Planted, irrigated roofs on existing buildings'],
  ['depave', 'Depave', 'Paving replaced with permeable, planted ground'],
  ['greening', 'Green bare land', 'Grass and shrubs on bare ground'],
]
const INTENSITY_LABEL: Record<Intervention, string> = {
  trees: 'Added tree canopy', park: 'Share of the area turned into park', water: 'Share of the area turned into water', cool_roof: 'Share of roofs coated',
  green_roof: 'Share of roofs planted', depave: 'Share of paving removed', greening: 'Share of bare ground greened',
}

export interface WhatIfProps {
  grid: GridInfo
  kind: Intervention
  setKind: (k: Intervention) => void
  intensity: number
  setIntensity: (v: number) => void
  drawing: boolean
  vertices: LatLng[]
  shape: LatLng[] | null
  startDrawing: () => void
  finish: () => void
  undo: () => void
  cancel: () => void
  run: () => void
  running: boolean
  error: string | null
  result: WhatIfResult | null
  view: View
  setView: (v: View) => void
  variable: 'ts' | 'ta'
  save: () => void
  saved: Saved[]
  rename: (key: string, name: string) => void
  remove: (key: string) => void
  compare: [string | null, string | null]
  setCompare: (c: [string | null, string | null]) => void
  hour: number
  allKinds: boolean
  exportUrl: string | null
}

export function WhatIfPanel(p: WhatIfProps) {
  const r = p.result
  const shapeArea = p.shape ? areaKm2(p.shape) : p.vertices.length >= 3 ? areaKm2(p.vertices) : 0
  return (
    <div className="space-y-5 p-4">
      <fieldset>
        <legend className="text-sm font-semibold">1. Choose an intervention</legend>
        <div className="mt-2 grid grid-cols-2 gap-2">
          {(p.allKinds ? [...KINDS, ...SERVER_KINDS] : KINDS).map(([k, label, hint]) => (
            <label key={k} className={`cursor-pointer rounded-md border p-2 text-sm ${p.kind === k ? 'border-(--river) bg-(--select)' : 'border-(--rule) bg-(--panel)'}`}>
              <input type="radio" name="kind" value={k} checked={p.kind === k} onChange={() => p.setKind(k)} className="sr-only" />
              <span className="block font-semibold">{label}</span>
              <span className="block text-xs text-(--ink-2)">{hint}</span>
            </label>
          ))}
        </div>
        <label htmlFor="intensity" className="mt-3 flex justify-between text-sm">
          <span>{INTENSITY_LABEL[p.kind]}</span><span className="font-semibold tabular-nums">{Math.round(p.intensity * 100)} %</span>
        </label>
        <input id="intensity" type="range" min={0.1} max={1} step={0.05} value={p.intensity} onChange={e => p.setIntensity(Number(e.target.value))}
          className="w-full" aria-valuetext={`${Math.round(p.intensity * 100)} percent`} data-testid="intensity" />
      </fieldset>

      <section aria-labelledby="draw-h">
        <h2 id="draw-h" className="text-sm font-semibold">2. Draw the area</h2>
        {!p.drawing && !p.shape && <p className="mt-1 text-sm text-(--ink-2)">Start drawing, then click the map to place corners.</p>}
        {p.drawing && <p className="mt-1 text-sm text-(--ink-2)" aria-live="polite">{p.vertices.length} corner{p.vertices.length === 1 ? '' : 's'} placed{p.vertices.length >= 3 ? `, ${shapeArea.toFixed(2)} km²` : ''}. Press Esc to cancel.</p>}
        {p.shape && !p.drawing && <p className="mt-1 text-sm">Area drawn: <span className="font-semibold tabular-nums">{shapeArea.toFixed(2)} km²</span></p>}
        <div className="mt-2 flex flex-wrap gap-2">
          {!p.drawing ? <button className="uc-btn" onClick={p.startDrawing} data-testid="draw">{p.shape ? 'Redraw' : 'Start drawing'}</button> : <>
            <button className="uc-btn uc-btn-primary" onClick={p.finish} disabled={p.vertices.length < 3} data-testid="finish">Finish</button>
            <button className="uc-btn" onClick={p.undo} disabled={!p.vertices.length}>Undo</button>
            <button className="uc-btn" onClick={p.cancel}>Cancel</button>
          </>}
        </div>
      </section>

      <section aria-labelledby="run-h">
        <h2 id="run-h" className="text-sm font-semibold">3. Run the model</h2>
        <button className="uc-btn uc-btn-primary mt-2" onClick={p.run} disabled={!p.shape || p.running} data-testid="run">
          {p.running ? 'Running…' : 'Run what-if'}
        </button>
        {p.running && <Loading what="Re-running the edited cells…" />}
        {p.error && <ErrorBox title="The what-if did not run" message={p.error} />}
      </section>

      {r && <Result {...p} r={r} />}
      <SavedList {...p} />
    </div>
  )
}

function Result(p: WhatIfProps & { r: WhatIfResult }) {
  const r = p.r
  return (
    <section aria-labelledby="res-h" className="rounded-md border border-(--rule) bg-(--panel) p-3" data-testid="whatif-result">
      <h2 id="res-h" className="text-sm font-semibold">Predicted change</h2>
      <fieldset className="mt-2">
        <legend className="sr-only">Map shows</legend>
        <div className="grid grid-cols-4 gap-1 rounded-md bg-(--sunken) p-1">
          {([['before', 'Before'], ['after', 'After'], ['delta', 'Change'], ['split', 'Side by side']] as const).map(([v, label]) => (
            <label key={v} className={`cursor-pointer rounded px-2 py-1 text-center text-sm ${p.view === v ? 'bg-(--panel) font-semibold shadow-sm' : 'text-(--ink-2)'}`}>
              <input type="radio" name="view" value={v} checked={p.view === v} onChange={() => p.setView(v)} className="sr-only" />{label}
            </label>
          ))}
        </div>
      </fieldset>
      <table className="mt-3 w-full text-sm">
        <thead className="text-left text-xs text-(--ink-2)"><tr><th scope="col"></th><th scope="col" className="text-right">Surface</th><th scope="col" className="text-right">Air (2 m)</th></tr></thead>
        <tbody className="tabular-nums">
          <tr><th scope="row" className="py-0.5 text-left font-normal">Average at {hourLabel(r.peakHour)}</th><td className="text-right font-semibold">{signed(r.meanDelta.ts)} °C</td><td className="text-right font-semibold">{signed(r.meanDelta.ta, 2)} °C</td></tr>
          <tr><th scope="row" className="py-0.5 text-left font-normal">Range (assumptions)</th><td className="text-right">{signed(r.range.ts[0])} to {signed(r.range.ts[1])}</td><td className="text-right">{signed(r.range.ta[0], 2)} to {signed(r.range.ta[1], 2)}</td></tr>
          <tr><th scope="row" className="py-0.5 text-left font-normal">Peak, any cell or hour</th><td className="text-right">{signed(r.peakDelta.ts)} °C</td><td className="text-right">{signed(r.peakDelta.ta, 2)} °C</td></tr>
        </tbody>
      </table>
      <p className="mt-2 text-xs text-(--ink-2)">{fmt(r.areaKm2, 2)} km², {r.affectedCells} cells re-run in {r.runtimeMs} ms. About {people(r.cooledPopulation)} residents live where the surface cools by 0.5 °C or more.</p>
      {(r.benefit || r.water || r.cost) && (
        <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-sm tabular-nums" data-testid="whatif-extras">
          {r.benefit && <><dt className="text-(--ink-2)">Residents whose air cools ≥ 0.1 °C</dt><dd>{people(r.benefit.population_air_cooled)} <span className="text-xs text-(--ink-2)">({people(r.benefit.range[0])} to {people(r.benefit.range[1])})</span></dd></>}
          {r.water && <><dt className="text-(--ink-2)">Added water use</dt><dd>{fmt(r.water.added_et_litres_per_day / 1000, 0)} m³/day</dd></>}
          {r.cost?.available && <><dt className="text-(--ink-2)">Capital, placeholder cost</dt><dd>{money(r.cost.capital, r.cost.currency)}</dd>
            <dt className="text-(--ink-2)">Maintenance per year</dt><dd>{money(r.cost.maintenance_per_year, r.cost.currency)}</dd></>}
        </dl>
      )}
      {r.cost?.available && <p className="mt-1 text-xs text-(--warn-ink)">{r.cost.source}</p>}
      {r.maintenance && <p className="mt-1 text-xs text-(--ink-2)">Upkeep: {r.maintenance}</p>}
      {r.lowConfidence.flag && (
        <div role="note" className="mt-2 rounded-md bg-(--warn-bg) p-2 text-xs text-(--warn-ink)" data-testid="low-confidence">
          <p className="font-semibold">Low confidence</p>
          <ul className="list-disc pl-4">{r.lowConfidence.reasons.map(x => <li key={x}>{x}</li>)}</ul>
        </div>
      )}
      <details className="mt-2 text-xs" open>
        <summary className="cursor-pointer font-semibold">Assumptions used</summary>
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-(--ink-2)">{r.assumptions.map(a => <li key={a}>{a}</li>)}</ul>
      </details>
      <p className="mt-2 text-xs text-(--ink-2)">{r.uncertaintyNote}</p>
      <p className="mt-1 text-xs text-(--ink-2)">{r.literature}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="uc-btn" onClick={p.save} data-testid="save">Save scenario</button>
        {p.exportUrl && <a className="uc-btn" href={p.exportUrl} download>Download scenario (JSON)</a>}
      </div>
    </section>
  )
}

function Thumb({ grid, r, variable }: { grid: GridInfo; r: WhatIfResult; variable: 'ts' | 'ta' }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const d = variable === 'ts' ? r.deltaTs : r.deltaTa
    if (ref.current) paint(ref.current, grid, d[r.peakHour], deltaScale(d))
  }, [grid, r, variable])
  return <canvas ref={ref} className="w-full rounded border border-(--rule) bg-(--panel)" style={{ imageRendering: 'pixelated' }}
    aria-label={`Change map for ${r.request.type} at ${hourLabel(r.peakHour)}`} role="img" />
}

function SavedList(p: WhatIfProps) {
  const [a, b] = p.compare
  const A = p.saved.find(s => s.key === a)?.result, B = p.saved.find(s => s.key === b)?.result
  const rows: [string, (r: WhatIfResult) => number, number][] = [
    ['Avg surface change (°C)', r => r.meanDelta.ts, 1], ['Peak surface change (°C)', r => r.peakDelta.ts, 1],
    ['Avg air change (°C)', r => r.meanDelta.ta, 2], ['Area (km²)', r => r.areaKm2, 2], ['Residents cooled ≥ 0.5 °C', r => r.cooledPopulation, 0],
  ]
  return (
    <section aria-labelledby="saved-h">
      <h2 id="saved-h" className="text-sm font-semibold">Saved scenarios</h2>
      {!p.saved.length ? <p className="mt-1 text-sm text-(--ink-2)">Saved scenarios appear here. They are kept in this browser and re-run when you come back.</p> : (
        <ul className="mt-2 space-y-1" data-testid="saved-list">
          {p.saved.map(s => (
            <li key={s.key} className="flex items-center gap-2 rounded border border-(--rule) bg-(--panel) px-2 py-1 text-sm">
              <span className="flex min-w-0 flex-1 items-center"><input defaultValue={s.name} maxLength={80} aria-label={`Name of scenario ${s.name}`} data-testid="scenario-name"
                className="min-w-0 flex-1 rounded border border-transparent bg-transparent px-1 hover:border-(--rule) focus:border-(--rule)"
                onBlur={e => { const v = e.target.value.trim(); if (v && v !== s.name) p.rename(s.key, v); else e.target.value = s.name }}
                onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }} />{s.result ? <span className="ml-1 text-xs text-(--ink-2)">({signed(s.result.meanDelta.ts)} °C)</span> : s.error ? <span className="ml-1 text-xs text-(--err-ink)">({s.error})</span> : <span className="ml-1 text-xs">(re-running…)</span>}</span>
              <button className="uc-btn px-2 py-0.5 text-xs" onClick={() => p.remove(s.key)} aria-label={`Delete ${s.name}`}>Delete</button>
            </li>
          ))}
        </ul>
      )}
      {p.saved.length >= 2 && (
        <div className="mt-3 space-y-2">
          <div className="grid grid-cols-2 gap-2">
            {[0, 1].map(i => (
              <label key={i} className="text-xs">Scenario {i === 0 ? 'A' : 'B'}
                <select className="mt-0.5 w-full rounded border border-(--rule) bg-(--panel) p-1 text-sm" value={p.compare[i] ?? ''}
                  onChange={e => { const c = [...p.compare] as [string | null, string | null]; c[i] = e.target.value || null; p.setCompare(c) }} data-testid={`compare-${i}`}>
                  <option value="">Choose…</option>
                  {p.saved.filter(s => s.result).map(s => <option key={s.key} value={s.key}>{s.name}</option>)}
                </select>
              </label>
            ))}
          </div>
          {A && B && (
            <div data-testid="compare">
              <div className="grid grid-cols-2 gap-2"><Thumb grid={p.grid} r={A} variable={p.variable} /><Thumb grid={p.grid} r={B} variable={p.variable} /></div>
              <table className="mt-2 w-full text-sm tabular-nums">
                <thead className="text-xs text-(--ink-2)"><tr><th scope="col" className="text-left"></th><th scope="col" className="text-right">A</th><th scope="col" className="text-right">B</th><th scope="col" className="text-right">B − A</th></tr></thead>
                <tbody>{rows.map(([label, f, d]) => (
                  <tr key={label}><th scope="row" className="py-0.5 text-left font-normal">{label}</th><td className="text-right">{fmt(f(A), d)}</td><td className="text-right">{fmt(f(B), d)}</td><td className="text-right font-semibold">{signed(f(B) - f(A), d)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
