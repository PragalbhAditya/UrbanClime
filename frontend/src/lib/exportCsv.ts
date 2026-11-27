import type { DataSource, ZoneRow } from '../backend/types'
import { fileStamp } from './format'

export function zonesCsv(rows: ZoneRow[], date: string, hour: number, scenario: string, source: DataSource): string {
  const head = ['rank', 'zone_id', 'name', 'mean_ts_c', 'peak_ts_c', 'mean_ta_c', 'population', 'exposed_population', 'risk', 'date', 'hour', 'scenario', 'data_source']
  const lines = rows.map(r => [r.rank, r.zoneId, `"${r.name}"`, r.meanTs.toFixed(2), r.peakTs.toFixed(2), r.meanTa.toFixed(2), r.population, r.exposed,
    r.risk.toFixed(1), date, hour, scenario, source].join(','))
  return [head.join(','), ...lines].join('\n') + '\n'
}

export const zonesFileName = (date: string, hour: number, scenario: string, source: DataSource) =>
  `urbanclime_zones_${fileStamp(date, hour, scenario, source)}.csv`

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
