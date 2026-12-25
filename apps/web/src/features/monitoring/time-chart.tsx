import { useState, type KeyboardEvent, type PointerEvent } from "react"
import { useWidth } from "@/lib/use-width"
import { evenStops } from "@/features/studio/results"
import { ahead } from "@/lib/sun"
import { neat } from "./stations"

export type Point = { at: number; value: number; low?: number; high?: number }
export type TimeLine = { name: string; color: string; dashed?: boolean; points: Point[] }

const HOUR = 3_600_000
const STEPS = [1, 2, 3, 6, 12, 24, 48, 72, 168, 336, 720, 2160].map((h) => h * HOUR)
const [HEIGHT, LEFT, RIGHT, TOP, BOTTOM] = [260, 44, 12, 10, 24]

const format = (zone: string, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: zone, ...options })
export const moment = (at: number | string, zone: string) =>
  format(zone, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(at))

const date = (at: number, zone: string) => format(zone, { weekday: "short", day: "numeric", month: "short", year: "numeric" }).format(new Date(at))

/** Splits a line where readings are missing, so that nothing is drawn that wasn't measured. */
export function runs<P extends { at: number }>(points: P[], step_s: number): P[][] {
  const found: P[][] = []
  points.forEach((point, i) => {
    if (i === 0 || point.at - points[i - 1]!.at > 2.5 * step_s * 1000) found.push([])
    found.at(-1)!.push(point)
  })
  return found
}

/** Where to mark time, on the clock of the place. Midnights carry the date. */
export function ticksFor(start: number, end: number, zone: string): [number, string][] {
  const step = STEPS.find((s) => (end - start) / s <= 6) ?? STEPS.at(-1)!
  const clock = (at: number) => at + ahead(at, zone)
  const day = format(zone, { day: "numeric", month: "short" })
  const time = format(zone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
  const ticks: [number, string][] = []
  for (let shown = Math.ceil(clock(start) / step) * step; ; shown += step) {
    const guess = shown - ahead(shown, zone)
    const at = shown - ahead(guess, zone)
    if (at > end) return ticks
    ticks.push([at, shown % (24 * HOUR) === 0 ? day.format(at) : time.format(at)])
  }
}

/** Lines over real time with gaps left open. The band shows the lowest and highest reading in each step. A mark is a time to set apart. */
export function TimeChart({ label, unit, zone, start, end, step_s, lines, mark }: {
  label: string; unit: string; zone: string; start: number; end: number; step_s: number; lines: TimeLine[]; mark?: { name: string; from: number; to: number }
}) { // prettier-ignore
  const [box, width] = useWidth<HTMLDivElement>(640)
  const [at, setAt] = useState<number | null>(null)

  const times = [...new Set(lines.flatMap((l) => l.points.map((p) => p.at)))].sort((a, b) => a - b)
  const values = lines.flatMap((l) => l.points.flatMap((p) => [p.low ?? p.value, p.high ?? p.value]))
  const stops = evenStops(Math.min(...values), Math.max(...values))
  const middle = (step_s * 1000) / 2 // a step's average belongs to its middle
  const x = (t: number) => LEFT + ((t - start) / (end - start)) * (width - LEFT - RIGHT)
  const y = (v: number) => HEIGHT - BOTTOM - ((v - stops[0]!) / (stops[4]! - stops[0]!)) * (HEIGHT - TOP - BOTTOM)
  const spot = (p: Point, v = p.value) => `${x(p.at + middle).toFixed(1)},${y(v).toFixed(1)}`

  const near = (t: number) => times.reduce((best, now) => (Math.abs(now - t) < Math.abs(best - t) ? now : best))
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const { left } = e.currentTarget.getBoundingClientRect()
    setAt(near(start + ((e.clientX - left - LEFT) / (width - LEFT - RIGHT)) * (end - start) - middle))
  }
  const step = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    if (!by) return
    e.preventDefault()
    const now = at === null ? times.length : times.indexOf(near(at))
    setAt(times[Math.min(times.length - 1, Math.max(0, now + by))]!)
  }
  const shown = at === null ? null : near(at)
  const read = (v: number) => `${neat(v)} ${unit}`

  return (
    <div className="grid gap-2">
      <div className="flex min-h-6 flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        {lines.map((l) => {
          const p = shown === null ? undefined : l.points.find((q) => q.at === shown)
          return (
            <span key={l.name} className="flex items-center gap-1.5">
              <svg width="18" height="4" aria-hidden><path d="M0 2H18" stroke={l.color} strokeWidth="2" strokeDasharray={l.dashed ? "5 3" : undefined} /></svg>
              {l.name}
              {p && <span className="font-medium tabular-nums">{read(p.value)}{p.low !== undefined && p.high !== p.low && ` (${neat(p.low)} to ${neat(p.high!)})`}</span>}
            </span>
          )
        })}
        {shown !== null && <span className="text-muted-foreground ml-auto tabular-nums">{step_s < 86_400 ? moment(shown, zone) : date(shown, zone)}</span>}
      </div>
      <div ref={box} className="relative" style={{ height: HEIGHT }}>
        <svg width={width} height={HEIGHT} role="img" aria-label={label} tabIndex={0} className="absolute inset-0 cursor-crosshair touch-pan-y" onPointerMove={point} onPointerDown={point} onPointerLeave={() => setAt(null)} onKeyDown={step} onBlur={() => setAt(null)}>
          {mark && (
            <g>
              <rect x={x(mark.from)} y={TOP} width={Math.max(2, x(mark.to) - x(mark.from))} height={HEIGHT - TOP - BOTTOM} className="fill-muted" />
              <text x={x(mark.from) - 6} y={TOP + 6} fontSize="12" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{mark.name}</text>
            </g>
          )}
          {stops.map((s) => (
            <g key={s}>
              <path d={`M${LEFT} ${y(s)}H${width - RIGHT}`} stroke="var(--border)" />
              <text x={LEFT - 8} y={y(s)} fontSize="12" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{s.toLocaleString("en-GB")}</text>
            </g>
          ))}
          {ticksFor(start, end, zone).map(([t, text]) => (
            <text key={t} x={Math.min(width - RIGHT - 16, Math.max(LEFT + 14, x(t)))} y={HEIGHT - 6} fontSize="12" textAnchor="middle" className="fill-muted-foreground">{text}</text>
          ))}
          {lines.map((l) => runs(l.points, step_s).map((run) => (
            <g key={`${l.name} ${run[0]!.at}`}>
              {run[0]!.low !== undefined && run.length > 1 && (
                <polygon points={[...run.map((p) => spot(p, p.high)), ...run.toReversed().map((p) => spot(p, p.low))].join(" ")} fill={l.color} opacity="0.18" />
              )}
              {run.length > 1
                ? <polyline points={run.map((p) => spot(p)).join(" ")} fill="none" stroke={l.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" strokeDasharray={l.dashed ? "6 4" : undefined} />
                : <circle cx={x(run[0]!.at + middle)} cy={y(run[0]!.value)} r="2.5" fill={l.color} />}
            </g>
          )))}
          {shown !== null && <path d={`M${x(shown + middle)} ${TOP}V${HEIGHT - BOTTOM}`} stroke="var(--foreground)" strokeWidth="0.75" />}
          {shown !== null && lines.map((l) => l.points.filter((p) => p.at === shown).map((p) => (
            <circle key={l.name} cx={x(p.at + middle)} cy={y(p.value)} r="4" fill={l.color} stroke="var(--card)" strokeWidth="2" />
          )))}
        </svg>
      </div>
    </div>
  )
}
