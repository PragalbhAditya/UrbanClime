/** The one interface every view talks to. BrowserBackend (synthetic, in-browser) and ApiBackend (FastAPI)
 *  both implement it, so views never know which is active. */
export type DataSource = 'synthetic' | 'real'
export const CLASSES = ['roof', 'paved', 'tree', 'lowveg', 'bare', 'water'] as const
export const CLASS_LABELS: Record<(typeof CLASSES)[number], string> = {
  roof: 'Roofs', paved: 'Paving & roads', tree: 'Trees', lowveg: 'Grass & crops', bare: 'Bare ground', water: 'Water',
}
export type LatLng = [number, number]
export type Intervention = 'trees' | 'park' | 'water' | 'cool_roof' | 'green_roof' | 'depave' | 'greening'

export interface DayInfo { date: string; label: string }

export interface GridInfo {
  mode: 'browser' | 'api'
  dataSource: DataSource
  sourceLabel: string            // e.g. "Synthetic data — in-browser demo model"
  runId: string
  ny: number
  nx: number
  cellSizeM: number
  /** display raster: bounds [[south, west], [north, east]], pixel -> cell id (null = identity) */
  display: { bounds: [LatLng, LatLng]; width: number; height: number; index: Int32Array | null }
  fractions: Float32Array[]      // 6 classes, each length ny*nx
  population: Float32Array
  vulnerable: Float32Array
  days: DayInfo[]
  overpassIst: string            // local clock time of the Landsat pass (name kept from the Patna-only API)
  placeName: string
  tz: string                     // local time label, e.g. IST, CEST, UTC+08
  place: { id: string; name: string; bbox: number[] } | null   // a modelled map view; null = the configured area
  uncertainty: { tsDay: string; tsNight: string; ta: string }
  ml: { shipped: boolean; reason: string }
}

export interface DayFields {
  date: string
  ts: Float32Array[]             // 24 hours, deg C, cell order
  ta: Float32Array[]
  range: { ts: [number, number]; ta: [number, number] }
}

export interface ZoneRow {
  rank: number
  zoneId: string
  name: string
  meanTs: number
  peakTs: number
  meanTa: number
  population: number
  exposed: number
  risk: number
  polygon: LatLng[]
}

export interface HotspotQuery { date: string; hour: number; by: 'temperature' | 'risk'; n: number; scenario: WhatIfResult | null }

export interface WhatIfRequest { date: string; type: Intervention; intensity: number; polygon: LatLng[] }

export interface WhatIfResult {
  id: string
  request: WhatIfRequest
  dataSource: DataSource
  areaKm2: number
  affectedCells: number
  runtimeMs: number
  peakHour: number
  meanDelta: { ts: number; ta: number }
  peakDelta: { ts: number; ta: number }
  range: { ts: [number, number]; ta: [number, number] }
  deltaTs: Float32Array[]        // 24 full-grid arrays (0 outside the edit)
  deltaTa: Float32Array[]
  assumptions: string[]
  lowConfidence: { flag: boolean; reasons: string[] }
  uncertaintyNote: string
  literature: string
  cooledPopulation: number       // people in cells cooled by >= 0.5 deg C (Ts, hottest hour)
  /** server only (v2): added evapotranspiration, residents whose air cools >= 0.1 deg C, costs from config.yaml */
  water?: { added_et_litres_per_day: number; range: [number, number]; note: string }
  benefit?: { population_air_cooled: number; range: [number, number]; vulnerable_air_cooled: number; person_degc: number; note: string }
  cost?: { available: boolean; currency?: string; capital?: number; maintenance_per_year?: number; source?: string; note?: string; basis?: string }
  maintenance?: string
}

export interface Metrics { n: number; rmse: number | null; mae: number | null; r2: number | null; bias: number | null }

export interface SourceBlock {
  available: boolean
  note: string
  metrics?: Metrics
  scatter?: [number, number][]   // [observed, model]
  byHour?: { hour: number; bias: number }[]
  extra?: string[]
}

export interface ValidationReport {
  dataSource: DataSource
  notice: string | null
  landsat: SourceBlock
  airport: SourceBlock
  loggers: SourceBlock
  ml: { shipped: boolean; reason: string }
}

export interface LoggerItem { loggerId: string; lat: number; lon: number; n: number; mode: string; metrics: Metrics; byHour: { hour: number; obs: number; model: number; bias: number }[] }
export interface LoggerResult { accepted: number; rejected: { line: number; error: string }[]; items: LoggerItem[]; overall: Metrics; note: string }

export interface AboutInfo {
  datasets: { name: string; provides: string; resolution: string; date: string }[]
  limits: string[]
  method: string
  riskFormula: string
  shap: { feature: string; mean_abs: number }[]
  mlShipped: boolean
}

export type Bbox = [number, number, number, number]   // lon_min, lat_min, lon_max, lat_max
export interface PlaceJob { status: 'idle' | 'running' | 'done' | 'error'; step?: string; message?: string; started?: string; place?: { name: string } }

export interface Backend {
  load(): Promise<GridInfo>
  day(date: string): Promise<DayFields>
  hotspots(q: HotspotQuery): Promise<ZoneRow[]>
  runWhatIf(req: WhatIfRequest): Promise<WhatIfResult>
  validation(date: string): Promise<ValidationReport>
  uploadLoggers(file: File, text: string, date: string): Promise<LoggerResult>
  about(): Promise<AboutInfo>
  /** Model any map view (API backend only). */
  placeStatus?(): Promise<PlaceJob>
  buildPlace?(bbox: Bbox): Promise<PlaceJob>
  clearPlace?(): Promise<PlaceJob>
}
