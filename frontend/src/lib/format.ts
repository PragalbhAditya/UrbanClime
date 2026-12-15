export const hourLabel = (h: number) => `${String(h).padStart(2, '0')}:00`
export const isNight = (h: number) => h < 6 || h >= 19
export const fmt = (v: number | null | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '–' : v.toFixed(d))
export const signed = (v: number | null | undefined, d = 1) =>
  v == null || !Number.isFinite(v) ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}`
export const people = (v: number) => (v >= 1e5 ? `${(v / 1e5).toFixed(1)} lakh` : Math.round(v).toLocaleString('en-IN'))
export const fileStamp = (date: string, hour: number, scenario: string, source: string) =>
  `${date}_${String(hour).padStart(2, '0')}00_${scenario.replace(/[^a-z0-9-]+/gi, '-')}_${source}`
/** [min, max] of the finite values (no spread: grids exceed the argument limit). */
export function extent(a: ArrayLike<number>): [number, number] {
  let lo = Infinity, hi = -Infinity
  for (let i = 0; i < a.length; i++) { const v = a[i]; if (Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v } }
  return lo <= hi ? [lo, hi] : [0, 1]
}
/** "2025-05-20" -> "20 May 2025" (read as a calendar date, not shifted by the viewer's timezone). */
export const prettyDate = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
