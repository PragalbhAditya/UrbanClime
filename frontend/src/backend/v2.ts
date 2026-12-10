/** Decision-support endpoints (docs/API.md, /api/v1 v2 routes). Server only: the in-browser demo has no v2 client,
 *  and every v2 module says so instead of showing an inert control. Arrays arrive as base64 envelopes. */
import { apiBase, decode, request, type Envelope } from './api'

export interface Provenance {
  data_mode: string; data_source: 'synthetic' | 'real'; synthetic: boolean; run_id: string
  model: { version: string; git_commit: string; config_hash: string; ml: string }
  aoi: { name: string; bbox: number[]; crs: string }; grid_m: number; resolution_note: string; processed: string
  sources: { name: string; acquired?: string }[]
}
interface Tagged { data_source: 'synthetic' | 'real'; run_id: string; date?: string; provenance: Provenance }
export type Maps<K extends string> = Record<K, Float32Array>
export interface Metrics { n: number; rmse: number; mae: number; r2: number; bias: number; pattern_rmse?: number }

export type Component = 'hazard' | 'exposure' | 'sensitivity' | 'adaptive'
export interface HviZone {
  zone_id: string; name: string; hvi: number; category: string; components: Record<Component, number>; dominant: Component
  dominant_label: string; population: number; vulnerable: number; exposed_high: number; vulnerable_high: number; mean_ts: number
  confidence_top20: number; recommendation: string; polygon: number[][]; center: [number, number]; rank: number
}
export interface Hvi extends Tagged {
  hour: number; weights: Record<Component, number>; components: Component[]; labels: Record<Component, string>; categories: string[]
  maps: Maps<'hvi' | 'category' | 'dominant' | 'stability' | `component_${Component}`>; zones: HviZone[]; excluded: string[]
  sensitivity: { draws: number; spearman_median: number; spearman_p05: number; one_at_a_time: { dropped: string; spearman: number }[]; hazard_noise_c: { ts: number; ta: number } }
  valid_cells: number; indicators: Record<Component, string[]>; note: string
}

export interface UtciClass { name: string; min_c: number; max_c: number | null; cells: number; population: number; vulnerable: number }
export interface Comfort extends Tagged {
  hour: number; shade: boolean; maps: Maps<'utci' | 'tmrt' | 'utci_max'>; classes: UtciClass[]; classes_daily_max: UtciClass[]
  hourly_pop_mean_utci: number[]; outside_validity_share: number; method: string; note: string
}
interface Stress { tmrt_c: number; utci_c: number | null; utci_category: string | null; pet_c: number }
export interface ComfortPoint extends Tagged { ts_c: number; ta_c: number; rh_pct: number; wind10_ms: number; sun: Stress; shade: Stress; note: string }

export interface PlanAlloc { zone_id: string; name: string; type: string; treated_m2: number; capital: number; maintenance_per_year: number; water_lpd: number; person_degc: number; hvi: number; center: [number, number]; polygon: number[][] }
export interface Plan {
  label: string; currency: string; capital: number; maintenance_per_year: number; water_lpd: number; water_lpd_range: [number, number]
  treated_m2: number; zones: number; by_type: Record<string, { zones: number; treated_m2: number; capital: number }>
  population_benefited: number; population_benefited_range: [number, number]; vulnerable_benefited: number
  population_surface_cooled: number; population_surface_cooled_range: [number, number]
  person_degc: number; person_degc_range: [number, number]; high_hvi_share: number | null; max_cooling_c: { ta: number; ts: number }
  cost_per_person_benefited: number | null; allocation: PlanAlloc[]; delta_ta: Float32Array; delta_ts: Float32Array
}
export interface OptimizeRequest {
  date: string; hour: number; budget: number; types?: string[]; zone_ids?: string[]
  caps?: { water_lpd?: number | null; area_m2?: number | null; canopy_m2?: number | null; maintenance?: number | null; max_zones?: number | null }
}
export interface Optimized extends Tagged { available: boolean; plans: Record<string, Plan>; currency: string; cost_source: string; notes: string[]; note?: string; hour: number }

export interface Job { kind: string; status: 'idle' | 'running' | 'done' | 'error'; step?: string; message?: string; started?: string; result?: unknown }

export interface ForecastDay {
  date: string; max_ta_c: number; mean_max_ta_c: number; max_utci_c: number; peak_hour: number; top_category: string; advice: string
  categories: Record<string, { cells: number; population: number; vulnerable: number }>
  imd_reference: { modelled_max_ta_c: number; note: string; [k: string]: unknown }
  priority_zones: { zone_id: string; name: string; population_very_strong: number; mean_max_utci: number; center: [number, number] }[]
}
export interface Forecast extends Tagged {
  available: boolean; disclaimer: string; note?: string; day?: number; days?: ForecastDay[]; tz?: string; model?: string
  weather?: { source: string; issued_utc: string; lattice_points: number }; maps?: Maps<'utci_max' | 'ta_max'>
  skill?: { available: boolean; note: string; source?: string; period?: [string, string]; months?: string
    by_lead?: { lead_days: number; n: number; bias: number; rmse: number; mae: number; hot_days_observed: number; hits_40: number; misses_40: number; false_alarms_40: number }[] }
}
export interface History extends Tagged {
  available: boolean; note: string; station?: string; source?: string; period?: [string, string]; days?: number
  by_year?: Record<string, { days_with_data: number; ge40: number; max: number; [k: string]: number }>
  hottest?: { date: string; max_c: number }[]; spells?: { start: string; end: string; days: number; max_c: number }[]
}

export interface ErrorMap extends Tagged {
  available: boolean; note?: string; notice?: string | null
  days?: (Metrics & { date: string; offset: number })[]; pooled?: Metrics; pooled_pattern_rmse?: number
  by_class?: Record<string, Metrics>; baselines?: { model: number; uniform: number; landcover_regression: number; train_days: number }
  histogram?: { edges: number[]; counts: number[] }; scatter?: [number, number][]
  maps?: Maps<'mean_residual' | 'count'>; ablation?: (Metrics & { stage: string })[]
  split?: { train: string[]; holdout: string[]; rule: string }
}
export interface Uncertainty extends Tagged {
  maps: Maps<'ts_day_rmse' | 'data_quality' | 'dq_thermal' | 'dq_optical' | 'extrapolation'>
  ts_day: { by_class_rmse: Record<string, number>; note: string }; ts_night: { note: string }; ta: { rmse: number | null; note: string }
  extrapolation: { share: number; features: { feature: string; share_of_cells: number }[]; note: string }
  data_quality: { n_scenes: number; definitions: Record<string, string>; mean_score: number; not_scored: string }
  distinction: string
}

export interface Datasets extends Tagged {
  catalogue: { name: string; provides: string; resolution: string; date: string; version?: string }[]
  files: { layer: string; source: string | null; created: string | null; bytes: number; valid_fraction?: number; integrity: string | null }[]
  runs: { date: string; run_id: string; layers: string[] }[]; integrity_note: string
}
export interface Loggers extends Tagged { items: { file: string; rows: number; bytes: number; metadata: Record<string, unknown> }[] }

export interface Turn { role: 'user' | 'assistant'; content: string }
export interface Answer extends Tagged { answer: string; engine: 'claude' | 'rules'; model: string | null; note: string; citations: string[]; unverified_citations: string[] }

export interface Section { id: string; title: string; text: string; table?: { columns: string[]; rows: (string | number | null)[][] } }
export interface ActionPlan extends Tagged {
  title: string; generated_utc: string; sections: Section[]
  zone_id: string | null; zones: { zone_id: string; name: string; category: string }[]
}

const json = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
const unpack = <T extends { maps?: Record<string, unknown> }>(r: T): T => {
  if (r.maps) for (const k of Object.keys(r.maps)) r.maps[k] = decode(r.maps[k] as Envelope)
  return r
}
const qs = (o: Record<string, string | number | boolean | null | undefined>) =>
  Object.entries(o).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')

export class V2 {
  readonly base: string
  constructor(url: string, private fetcher: typeof fetch = (...a) => fetch(...a)) { this.base = apiBase(url) }
  private get<T = any>(path: string, init?: RequestInit) { return request<T>(this.fetcher, this.base, path, init) }

  hvi(date: string, w?: Partial<Record<Component, number>>) { return this.get<Hvi>(`/hvi?${qs({ date, ...w })}`).then(unpack) }
  comfort(date: string, hour: number, shade: boolean) { return this.get<Comfort>(`/comfort?${qs({ date, hour, shade })}`).then(unpack) }
  comfortPoint(date: string, lon: number, lat: number, hour: number) { return this.get<ComfortPoint>(`/comfort/point?${qs({ date, lon, lat, hour })}`) }
  async optimize(req: OptimizeRequest) {
    const r = await this.get<Optimized>('/optimizer', json(req))
    for (const p of Object.values(r.plans)) {
      p.delta_ta = decode(p.delta_ta as unknown as Envelope)
      p.delta_ts = decode(p.delta_ts as unknown as Envelope)
    }
    return r
  }
  job(kind: 'optimizer' | 'forecast' | 'history') { return this.get<Job>(`/jobs/${kind}`) }
  startJob(kind: 'optimizer' | 'forecast' | 'history', body?: { date?: string; hour?: number }) { return this.get<Job>(`/jobs/${kind}`, json(body ?? {})) }
  forecast(day = 0) { return this.get<Forecast>(`/forecast?day=${day}`).then(unpack) }
  history() { return this.get<History>('/forecast/history') }
  errormap() { return this.get<ErrorMap>('/validation/errormap').then(unpack) }
  uncertainty(date: string) { return this.get<Uncertainty>(`/uncertainty?date=${date}`).then(unpack) }
  datasets(verify = false) { return this.get<Datasets>(`/datasets?verify_hashes=${verify}`) }
  downloadUrl(layer: string) { return `${this.base}/datasets/download?layer=${encodeURIComponent(layer)}` }
  loggers() { return this.get<Loggers>('/loggers') }
  ask(question: string, date: string, history: Turn[]) { return this.get<Answer>('/assistant', json({ question, date, history: history.slice(-12) })) }
  actionPlan(date: string, zoneId?: string) { return this.get<ActionPlan>(`/actionplan?date=${date}${zoneId ? `&zone_id=${encodeURIComponent(zoneId)}` : ''}`) }
  scenarioExportUrl(id: string) { return `${this.base}/scenarios/${encodeURIComponent(id)}/export` }

  /** Start a background job and resolve when it finishes; onStep reports progress text. */
  async runJob(kind: 'optimizer' | 'forecast' | 'history', body: { date?: string; hour?: number } | undefined, onStep: (s: string) => void, everyMs = 2000): Promise<Job> {
    let j = await this.startJob(kind, body)
    while (j.status === 'running') {
      onStep(j.step ?? 'Working')
      await new Promise(r => setTimeout(r, everyMs))
      j = await this.job(kind)
    }
    if (j.status === 'error') throw new Error(j.message ?? `${kind} job failed`)
    return j
  }
}

/** Same switch as createBackend: VITE_API_URL set -> server; unset -> in-browser demo (no v2). */
export function createV2(): V2 | null {
  const url = import.meta.env.VITE_API_URL as string | undefined
  return url ? new V2(url) : null
}
