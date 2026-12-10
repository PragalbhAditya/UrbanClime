/** ApiBackend: talks to the FastAPI service (docs/API.md). Arrays arrive as base64 envelopes. */
import { parseLoggerCsv } from '../lib/csv'
import { toGeoJSON } from '../lib/geo'
import type { AboutInfo, Backend, Bbox, DayFields, GridInfo, HotspotQuery, LatLng, LoggerResult, PlaceJob, SourceBlock, ValidationReport, WhatIfRequest, WhatIfResult, ZoneRow } from './types'

export interface Envelope { shape: number[]; dtype: 'int16' | 'uint8' | 'int32' | 'float32'; scale: number; nodata: number | null; data: string }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public detail?: unknown) { super(message) }
}

function bytes(b64: string): ArrayBuffer {
  const bin = atob(b64)
  const out = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
  return out.buffer
}

/** Decode an envelope to Float32 (int16 nodata -> NaN). Leading dimension split into a list when ndim > 2. */
export function decode(env: Envelope): Float32Array {
  const buf = bytes(env.data)
  const raw = env.dtype === 'int16' ? new Int16Array(buf) : env.dtype === 'uint8' ? new Uint8Array(buf)
    : env.dtype === 'int32' ? new Int32Array(buf) : new Float32Array(buf)
  const out = new Float32Array(raw.length)
  for (let i = 0; i < raw.length; i++) out[i] = env.dtype === 'int16' && raw[i] === env.nodata ? NaN : raw[i] * env.scale
  return out
}

export function split(arr: Float32Array, shape: number[]): Float32Array[] {
  const per = shape.slice(1).reduce((a, b) => a * b, 1)
  return Array.from({ length: shape[0] }, (_, i) => arr.subarray(i * per, (i + 1) * per))
}

export const toLatLng = (ring: number[][]): LatLng[] => ring.map(([lon, lat]) => [lat, lon])
export const apiBase = (url: string) => `${url === '/' ? '' : url.replace(/\/$/, '')}/api/v1`

/** One request path for every endpoint: network failure and API errors both become an ApiError with a readable message. */
export async function request<T = any>(fetcher: typeof fetch, base: string, path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try { res = await fetcher(`${base}${path}`, init) } catch {
    throw new ApiError(0, 'network', `Cannot reach the UrbanClime API at ${base}. Is the backend running (make serve)?`)
  }
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, body.code ?? 'error', body.message ?? `Request failed (${res.status}).`, body.detail)
  return body as T
}

export class ApiBackend implements Backend {
  private base: string
  private grid: GridInfo | null = null
  constructor(url: string, private fetcher: typeof fetch = (...a) => fetch(...a)) {
    this.base = apiBase(url)
  }

  private get<T = any>(path: string, init?: RequestInit): Promise<T> { return request<T>(this.fetcher, this.base, path, init) }

  async load(): Promise<GridInfo> {
    const g = await this.get('/grid')
    const [ny, nx] = g.shape
    const fr = decode(g.fractions)
    this.grid = {
      mode: 'api', dataSource: g.data_source, runId: g.run_id,
      sourceLabel: g.data_source === 'synthetic' ? 'Synthetic data — server physics model (sample mode)'
        : g.place ? 'Real open-data inputs; Patna-calibrated physics, not validated here' : 'Real data — open inputs, calibrated model',
      placeName: g.place_name ?? 'Patna', tz: g.tz ?? 'IST', place: g.place ?? null,
      ny, nx, cellSizeM: g.cell_size_m,
      display: { bounds: g.display.bounds, width: g.display.width, height: g.display.height, index: Int32Array.from(decode(g.display.index)) },
      fractions: split(fr, [6, ny, nx]), population: decode(g.population), vulnerable: decode(g.vulnerable),
      days: g.dates, overpassIst: g.overpass_ist,
      uncertainty: { tsDay: g.uncertainty.ts_day, tsNight: g.uncertainty.ts_night, ta: g.uncertainty.ta }, ml: g.ml,
    }
    return this.grid
  }

  async day(date: string): Promise<DayFields> {
    const [ts, ta] = await Promise.all(['ts', 'ta'].map(v => this.get(`/temperature?date=${date}&variable=${v}`)))
    return { date, ts: split(decode(ts.array), ts.array.shape), ta: split(decode(ta.array), ta.array.shape), range: { ts: ts.range, ta: ta.range } }
  }

  async hotspots(q: HotspotQuery): Promise<ZoneRow[]> {
    const sc = q.scenario ? `&scenario_id=${q.scenario.id}` : ''
    const r = await this.get(`/hotspots?date=${q.date}&hour=${q.hour}&by=${q.by}&n=${q.n}${sc}`)
    return r.items.map((z: any) => ({ rank: z.rank, zoneId: z.zone_id, name: z.name, meanTs: z.mean_ts, peakTs: z.peak_ts, meanTa: z.mean_ta,
      population: z.population, exposed: z.exposed, risk: z.risk, polygon: toLatLng(z.polygon) }))
  }

  async runWhatIf(req: WhatIfRequest): Promise<WhatIfResult> {
    const r = await this.get('/whatif', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ date: req.date, type: req.type, intensity: req.intensity, polygon: toGeoJSON(req.polygon) }) })
    return mapWhatIf(r, req, this.grid!)
  }

  async validation(date: string): Promise<ValidationReport> {
    return mapValidation(await this.get(`/validation?date=${date}`))
  }

  async uploadLoggers(file: File, text: string, date: string): Promise<LoggerResult> {
    parseLoggerCsv(text)                                   // validate in the browser first (line-level errors)
    const fd = new FormData()
    fd.append('file', file)
    fd.append('date', date)
    const r = await this.get('/loggers', { method: 'POST', body: fd })
    return { accepted: r.accepted, rejected: r.rejected, overall: r.overall, note: r.note,
      items: r.items.map((it: any) => ({ loggerId: it.logger_id, lat: it.lat, lon: it.lon, n: it.n, mode: it.mode, metrics: it.metrics, byHour: it.by_hour })) }
  }

  placeStatus(): Promise<PlaceJob> { return this.get('/place') }
  buildPlace(bbox: Bbox): Promise<PlaceJob> {
    return this.get('/place', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ bbox }) })
  }
  clearPlace(): Promise<PlaceJob> { return this.get('/place', { method: 'DELETE' }) }

  async about(): Promise<AboutInfo> {
    const a = await this.get('/about')
    const datasets = [...a.datasets, ...(a.reference_datasets ?? []).map((d: any) => ({ ...d, name: `${d.name} (used in real mode)` }))]
    return { datasets, limits: a.limits, method: a.method, riskFormula: a.risk_formula, shap: a.shap, mlShipped: a.ml_shipped }
  }
}

export function mapWhatIf(r: any, req: WhatIfRequest, grid: GridInfo): WhatIfResult {
  const w = r.window
  const expand = (env: Envelope) => {
    const win = split(decode(env), env.shape)
    return win.map(a => {
      const full = new Float32Array(grid.ny * grid.nx)
      for (let i = 0; i < w.nrows; i++) for (let j = 0; j < w.ncols; j++) full[(w.row0 + i) * grid.nx + w.col0 + j] = a[i * w.ncols + j]
      return full
    })
  }
  const dTs = expand(r.delta_ts), dTa = expand(r.delta_ta)
  let cooled = 0
  dTs[r.peak_hour].forEach((d, k) => { if (d <= -0.5) cooled += grid.population[k] })
  return {
    id: r.scenario_id, request: req, dataSource: r.data_source, areaKm2: r.area_km2, affectedCells: r.affected_cells, runtimeMs: r.runtime_ms,
    peakHour: r.peak_hour, meanDelta: r.mean_delta_c, peakDelta: r.peak_delta_c, range: r.range_c, deltaTs: dTs, deltaTa: dTa,
    assumptions: r.assumptions, lowConfidence: r.low_confidence, uncertaintyNote: r.uncertainty_note, literature: r.literature_range,
    cooledPopulation: Math.round(cooled),
    water: r.water, benefit: r.benefit, cost: r.cost, maintenance: r.maintenance,
  }
}

export function mapValidation(v: any): ValidationReport {
  const block = (b: any, metricsKey?: (x: any) => any): SourceBlock => b ? ({
    available: !!b.available, note: b.note ?? '', metrics: b.available ? (metricsKey ? metricsKey(b) : b.metrics) : undefined,
    scatter: b.scatter, byHour: b.by_hour,
  }) : { available: false, note: 'Not reported.' }
  const land = block(v.landsat, b => b.holdout.physics_ml && v.ml?.shipped ? b.holdout.physics_ml : b.holdout.physics)
  if (v.landsat?.available) {
    const h = v.landsat
    land.extra = [`${h.n_scenes.train} calibration scenes, ${h.n_scenes.holdout} held-out scenes (never used for fitting).`,
      `Held-out RMSE before calibration: ${h.prior_holdout.rmse.toFixed(2)} °C; physics after calibration: ${h.holdout.physics.rmse.toFixed(2)} °C` +
      (h.holdout.physics_ml ? `; physics + ML: ${h.holdout.physics_ml.rmse.toFixed(2)} °C.` : '.')]
    const pat = h.pattern?.[v.ml?.shipped ? 'physics_ml' : 'physics']
    if (pat?.anomaly_metrics) {
      land.extra.push(`Spatial pattern on the held-out days (each day's overall offset removed): RMSE ${pat.anomaly_metrics.rmse.toFixed(2)} °C, ` +
        `R² ${pat.anomaly_metrics.r2.toFixed(2)}, mean spatial correlation ${pat.mean_spatial_r.toFixed(2)}. ` +
        `Daily offsets: ${pat.per_scene.map((x: any) => `${x.date} ${x.offset > 0 ? '+' : ''}${x.offset.toFixed(1)} °C`).join(', ')} — mostly from the weather inputs.`)
    }
  }
  const loggers = block(v.loggers, b => b.overall)
  if (v.loggers?.items?.length) loggers.byHour = v.loggers.items[0].by_hour
  return { dataSource: v.data_source, notice: v.notice, landsat: land, airport: block(v.airport), loggers, ml: v.ml ?? { shipped: false, reason: '' } }
}
