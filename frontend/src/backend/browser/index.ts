/** BrowserBackend: the whole app on a synthetic city, no server. Every output is tagged synthetic. */
import { metrics } from '../../lib/metrics'
import { inside, areaKm2 } from '../../lib/geo'
import { istHour } from '../../lib/csv'
import { parseLoggerCsv } from '../../lib/csv'
import { blockZones, RISK_FORMULA, rankZones, zoneTable } from '../../lib/zones'
import type { AboutInfo, Backend, DayFields, GridInfo, HotspotQuery, LoggerResult, ValidationReport, WhatIfRequest, WhatIfResult, ZoneRow } from '../types'
import { BOUNDS, cellLatLng, DLAT, DLNG, makeCity, NX, NY, WATER } from './city'
import { applyEdit, baseSurface, BROWSER_KINDS, DAYS, simulate, type BrowserIntervention, type Surface } from './model'


function percentileRange(arrs: Float32Array[]): [number, number] {
  const sample: number[] = []
  for (const a of arrs) for (let i = 0; i < a.length; i += 7) sample.push(a[i])
  sample.sort((x, y) => x - y)
  return [sample[Math.floor(sample.length * 0.01)], sample[Math.floor(sample.length * 0.99)]]
}

export class BrowserBackend implements Backend {
  private city = makeCity(42)
  private base: Surface = baseSurface(this.city)
  private days = new Map<string, DayFields>()
  private zones = blockZones(NY, NX, cellLatLng)
  private land = Float32Array.from(this.city.fr[WATER], w => 1 - w)

  async load(): Promise<GridInfo> {
    return {
      mode: 'browser', dataSource: 'synthetic', sourceLabel: 'Synthetic data — in-browser demo model', runId: 'browser-demo-seed42',
      ny: NY, nx: NX, cellSizeM: 100, display: { bounds: BOUNDS, width: NX, height: NY, index: null },
      fractions: this.city.fr, population: this.city.pop, vulnerable: this.city.vuln,
      days: DAYS.map(d => ({ date: d.date, label: d.label })), overpassIst: '10:20', placeName: 'Patna', tz: 'IST', place: null,
      uncertainty: {
        tsDay: 'Not applicable: synthetic demo data, no satellite comparison',
        tsNight: 'Modelled, not satellite-observed (synthetic demo)',
        ta: 'Not applicable: synthetic demo data',
      },
      ml: { shipped: false, reason: 'The in-browser demo runs a toy model with no ML layer' },
    }
  }

  async day(date: string): Promise<DayFields> {
    const cached = this.days.get(date)
    if (cached) return cached
    const d = DAYS.find(x => x.date === date)
    if (!d) throw new Error(`No modelled day ${date}.`)
    const { ts, ta } = simulate(this.base, d)
    const out = { date, ts, ta, range: { ts: percentileRange(ts), ta: percentileRange(ta) } }
    this.days.set(date, out)
    return out
  }

  async hotspots(q: HotspotQuery): Promise<ZoneRow[]> {
    const day = await this.day(q.date)
    let ts = day.ts[q.hour], ta = day.ta[q.hour]
    if (q.scenario) {
      ts = ts.map((v, i) => v + q.scenario!.deltaTs[q.hour][i])
      ta = ta.map((v, i) => v + q.scenario!.deltaTa[q.hour][i])
    }
    return rankZones(zoneTable(this.zones, ts, ta, this.city.pop, this.city.vuln, this.land), q.by, q.n)
  }

  async runWhatIf(req: WhatIfRequest): Promise<WhatIfResult> {
    const t0 = performance.now()
    const d = DAYS.find(x => x.date === req.date)
    if (!d) throw new Error(`No modelled day ${req.date}.`)
    if (!BROWSER_KINDS.includes(req.type as BrowserIntervention)) throw new Error(`${req.type} needs the server model (make serve).`)
    if (req.polygon.length < 3) throw new Error('Draw at least three points.')
    const area = areaKm2(req.polygon)
    if (area > 25) throw new Error(`The shape covers ${area.toFixed(1)} km²; the limit is 25 km².`)
    const cells: number[] = []
    const lats = req.polygon.map(p => p[0]), lngs = req.polygon.map(p => p[1])
    const r0 = Math.max(0, Math.floor((BOUNDS[1][0] - Math.max(...lats)) / DLAT)), r1 = Math.min(NY - 1, Math.ceil((BOUNDS[1][0] - Math.min(...lats)) / DLAT))
    const c0 = Math.max(0, Math.floor((Math.min(...lngs) - BOUNDS[0][1]) / DLNG)), c1 = Math.min(NX - 1, Math.ceil((Math.max(...lngs) - BOUNDS[0][1]) / DLNG))
    for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) {
      const [la, ln] = cellLatLng(r + 0.5, c + 0.5)
      if (inside([la, ln], req.polygon)) cells.push(r * NX + c)
    }
    if (!cells.length) throw new Error('The shape does not cover any 100 m cell of the modelled area.')
    const base = await this.day(req.date)
    const runs = [0, 1, 2].map(v => applyEdit(this.base, cells, req.type as BrowserIntervention, req.intensity, v))
    const sims = runs.map(r => simulate(r.s, d))
    const deltas = sims.map(sm => ({ ts: sm.ts.map((a, h) => a.map((v, i) => v - base.ts[h][i])), ta: sm.ta.map((a, h) => a.map((v, i) => v - base.ta[h][i])) }))
    const meanAt = (arrs: Float32Array[], h: number) => cells.reduce((s, k) => s + arrs[h][k], 0) / cells.length
    let peakHour = 0, best = -Infinity
    for (let h = 0; h < 24; h++) { const m = meanAt(base.ts, h); if (m > best) { best = m; peakHour = h } }
    const minOver = (arrs: Float32Array[]) => Math.min(...arrs.map(a => cells.reduce((m, k) => Math.min(m, a[k]), Infinity)))
    const c = deltas[0]
    const sortPair = (a: number, b: number): [number, number] => (a <= b ? [a, b] : [b, a])
    const reasons: string[] = []
    if (area > 4) reasons.push(`Large edit (${area.toFixed(1)} km² > 4 km²): neighbourhood feedbacks are not modelled.`)
    if (req.intensity > 0.6) reasons.push(`Intense edit (${Math.round(req.intensity * 100)} % > 60 %).`)
    let cooled = 0
    for (const k of cells) if (c.ts[peakHour][k] <= -0.5) cooled += this.city.pop[k]
    return {
      id: `b-${req.type}-${Math.round(req.intensity * 100)}-${cells.length}-${cells[0]}`, request: req, dataSource: 'synthetic',
      areaKm2: area, affectedCells: cells.length, runtimeMs: Math.round(performance.now() - t0), peakHour,
      meanDelta: { ts: meanAt(c.ts, peakHour), ta: meanAt(c.ta, peakHour) },
      peakDelta: { ts: minOver(c.ts), ta: minOver(c.ta) },
      range: { ts: sortPair(meanAt(deltas[1].ts, peakHour), meanAt(deltas[2].ts, peakHour)), ta: sortPair(meanAt(deltas[1].ta, peakHour), meanAt(deltas[2].ta, peakHour)) },
      deltaTs: c.ts, deltaTa: c.ta, assumptions: runs[0].notes, lowConfidence: { flag: reasons.length > 0, reasons },
      uncertaintyNote: 'Range = the same edit at 70 % and 130 % strength. Toy model on a synthetic city: these numbers only demonstrate the workflow.',
      literature: LITERATURE[req.type], cooledPopulation: Math.round(cooled),
    }
  }

  async validation(): Promise<ValidationReport> {
    return {
      dataSource: 'synthetic',
      notice: 'In-browser demo: there are no satellite scenes or airport records here, and any logger comparison is against a synthetic city. Metrics only test the pipeline.',
      landsat: { available: false, note: 'No satellite comparison in the in-browser demo. Run the API (sample or real mode) to see calibration and held-out metrics.' },
      airport: { available: false, note: 'No airport records: real airport data cannot validate a synthetic city, and none are ever generated.' },
      loggers: { available: false, note: 'No logger data uploaded yet. Upload a CSV to run the comparison.' },
      ml: { shipped: false, reason: 'The in-browser demo has no ML layer.' },
    }
  }

  async uploadLoggers(_file: File, text: string, date: string): Promise<LoggerResult> {
    const parsed = parseLoggerCsv(text, [BOUNDS[0][1], BOUNDS[0][0], BOUNDS[1][1], BOUNDS[1][0]])
    const day = await this.day(date)
    const byLogger = new Map<string, typeof parsed.rows>()
    for (const r of parsed.rows) byLogger.set(r.loggerId, [...(byLogger.get(r.loggerId) ?? []), r])
    const allM: number[] = [], allO: number[] = []
    const items = [...byLogger].map(([id, rows]) => {
      const lat = rows[0].lat, lon = rows[0].lon
      const r = Math.min(NY - 1, Math.max(0, Math.floor((BOUNDS[1][0] - lat) / DLAT)))
      const c = Math.min(NX - 1, Math.max(0, Math.floor((lon - BOUNDS[0][1]) / DLNG)))
      const sums = new Map<number, number[]>()
      for (const row of rows) { const h = istHour(row.time); sums.set(h, [...(sums.get(h) ?? []), row.tempC]) }
      const byHour = [...sums].sort((a, b) => a[0] - b[0]).map(([h, v]) => {
        const obs = v.reduce((s, x) => s + x, 0) / v.length
        const model = day.ta[h][r * NX + c]
        allM.push(model); allO.push(obs)
        return { hour: h, obs, model, bias: model - obs }
      })
      return { loggerId: id, lat, lon, n: rows.length, mode: `composite: hour-of-day means vs synthetic day ${date}`,
        metrics: metrics(byHour.map(b => b.model), byHour.map(b => b.obs)), byHour }
    })
    return { accepted: parsed.rows.length, rejected: parsed.rejected, items, overall: metrics(allM, allO),
      note: 'In-browser demo: compared with a synthetic city, so these metrics only test the pipeline.' }
  }

  async about(): Promise<AboutInfo> {
    return {
      datasets: [
        { name: 'UrbanClime synthetic Patna-like city (seeded generator)', provides: 'All inputs in this demo: land cover, population and weather', resolution: '~100 m', date: 'Synthetic days, not real dates' },
        { name: 'Landsat 8/9 Collection 2 Level 2', provides: 'Real mode: land surface temperature for calibration', resolution: '100 m thermal (30 m delivered)', date: 'Pre-monsoon scenes 2021–2025, ~10:20 IST' },
        { name: 'Sentinel-2 L2A + Cloud Score+', provides: 'Real mode: NDVI, NDWI, albedo', resolution: '10–20 m', date: 'Pre-monsoon composite' },
        { name: 'ESA WorldCover v200', provides: 'Real mode: land-cover fractions', resolution: '10 m', date: '2021' },
        { name: 'SRTM GL1', provides: 'Real mode: elevation', resolution: '30 m', date: '2000' },
        { name: 'ERA5-Land hourly', provides: 'Real mode: weather forcing', resolution: '0.1° (~9–11 km)', date: 'Each modelled day + 48 h spin-up' },
        { name: 'Google Open Buildings 2.5D', provides: 'Real mode: roofs and building height', resolution: '4 m effective', date: '2023' },
        { name: 'WorldPop R2025A + 2020 age/sex', provides: 'Real mode: population and vulnerable groups', resolution: '~93 m', date: '2025 / 2020' },
        { name: 'Patna airport (VEPT) and loggers', provides: 'Real mode: air-temperature validation', resolution: 'Point', date: 'Run dates' },
      ],
      limits: [
        'This demo runs a toy diurnal model in your browser; the calibrated physics model runs on the server (API mode).',
        'Landsat passes about 10:20 IST only, so night values are modelled, not satellite-observed.',
        'No anthropogenic heat or street-canyon effects: night-time air heat islands are likely underestimated.',
        '100 m cells give neighbourhood-scale results, not street- or building-scale ones.',
        'What-if results are estimates with assumption ranges, not guarantees.',
      ],
      method: 'Each 100 m cell is a mix of six surfaces. In API mode the server solves the surface energy balance for each surface every 10 minutes, calibrated against Landsat, and derives 2 m air temperature with a downwind mixing kernel. This in-browser demo uses a simplified toy diurnal model so the app runs with no server.',
      riskFormula: RISK_FORMULA, shap: [], mlShipped: false,
    }
  }
}

const LITERATURE: Record<string, string> = {
  trees: 'Published: urban trees run 0–4 K (southern Europe) to 8–12 K (central Europe) cooler in surface temperature than continuous urban fabric (Schwaab et al. 2021); air cooling is far smaller (Ziter et al. 2019).',
  park: 'Published: parks average ~0.94 °C cooler in air temperature than their surroundings (Bowler et al. 2010).',
  water: 'Published: urban blue space cools air by ~2.5 K by day on average (Völker et al. 2013) and can warm at night.',
  cool_roof: 'Published: cool roofs lower average urban air temperature by ~0.1–0.33 K (mean ~0.2 K) per 0.1 rise in roof albedo (Santamouris 2014).',
}
