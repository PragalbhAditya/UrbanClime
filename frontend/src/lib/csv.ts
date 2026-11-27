/** Logger CSV parser (browser-side validation). Header: logger_id,lat,lon,timestamp,temp_c.
 *  Leading "# key=value" lines are metadata (height, shielding). Bad lines are skipped and reported with their
 *  1-based line number. Timestamps without a timezone are taken as IST (UTC+5:30). */
export const MAX_BYTES = 5 * 1024 * 1024
export const HEADER = ['logger_id', 'lat', 'lon', 'timestamp', 'temp_c']

export interface LoggerRow { loggerId: string; lat: number; lon: number; time: Date; tempC: number }
export interface ParsedCsv { rows: LoggerRow[]; rejected: { line: number; error: string }[]; meta: Record<string, string> }

export class CsvError extends Error {
  constructor(public line: number, message: string) { super(`Line ${line}: ${message}`) }
}

function splitLine(line: string): string[] {
  const out: string[] = []
  let cur = ''
  let quoted = false
  for (const ch of line) {
    if (ch === '"') quoted = !quoted
    else if (ch === ',' && !quoted) { out.push(cur.trim()); cur = '' }
    else cur += ch
  }
  out.push(cur.trim())
  return out
}

function parseTime(s: string): Date | null {
  const iso = s.trim().replace(' ', 'T')
  if (!/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$/.test(iso)) return null
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso)
  const d = new Date(hasZone ? iso : `${iso.length === 10 ? iso + 'T00:00:00' : iso}+05:30`)
  return Number.isNaN(d.getTime()) ? null : d
}

export function parseLoggerCsv(text: string, bounds?: [number, number, number, number]): ParsedCsv {
  if (new Blob([text]).size > MAX_BYTES) throw new CsvError(0, 'File is larger than 5 MB.')
  const lines = text.split(/\r?\n/)
  const meta: Record<string, string> = {}
  let i = 0
  while (i < lines.length && (lines[i].startsWith('#') || lines[i].trim() === '')) {
    const m = lines[i].match(/^#\s*([^=]+)=(.*)$/)
    if (m) meta[m[1].trim()] = m[2].trim()
    i++
  }
  if (i >= lines.length) throw new CsvError(Math.max(i, 1), 'No header line found.')
  const header = splitLine(lines[i]).map(h => h.toLowerCase())
  const missing = HEADER.filter(h => !header.includes(h))
  if (missing.length) throw new CsvError(i + 1, `Header must be ${HEADER.join(',')} (missing: ${missing.join(', ')}).`)
  const col = (name: string) => header.indexOf(name)
  const rows: LoggerRow[] = []
  const rejected: ParsedCsv['rejected'] = []
  for (let k = i + 1; k < lines.length; k++) {
    const raw = lines[k]
    const line = k + 1
    if (!raw.trim() || raw.startsWith('#')) continue
    const v = splitLine(raw)
    if (v.length !== header.length) { rejected.push({ line, error: `Expected ${header.length} fields, got ${v.length}.` }); continue }
    const lat = Number(v[col('lat')]), lon = Number(v[col('lon')]), temp = Number(v[col('temp_c')])
    if (v[col('lat')] === '' || v[col('lon')] === '' || v[col('temp_c')] === '' || [lat, lon, temp].some(x => !Number.isFinite(x))) {
      rejected.push({ line, error: 'lat, lon and temp_c must be numbers.' }); continue
    }
    if (temp < -10 || temp > 60) { rejected.push({ line, error: `temp_c ${temp} is outside −10…60 °C.` }); continue }
    if (bounds && !(lon >= bounds[0] && lon <= bounds[2] && lat >= bounds[1] && lat <= bounds[3])) {
      rejected.push({ line, error: 'Location is outside the modelled area.' }); continue
    }
    const t = parseTime(v[col('timestamp')])
    if (!t) { rejected.push({ line, error: `Unreadable timestamp "${v[col('timestamp')]}" (use ISO 8601).` }); continue }
    const id = v[col('logger_id')]
    if (!id) { rejected.push({ line, error: 'logger_id is empty.' }); continue }
    rows.push({ loggerId: id, lat, lon, time: t, tempC: temp })
  }
  if (!rows.length) {
    const first = rejected[0]
    throw new CsvError(first ? first.line : i + 2, first ? first.error : 'No data rows.')
  }
  return { rows, rejected, meta }
}

/** Local IST hour (0–23) of a Date. */
export const istHour = (d: Date) => new Date(d.getTime() + 5.5 * 3600e3).getUTCHours()
