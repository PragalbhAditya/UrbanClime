import { evenStops } from "./results"

export type Line = { name: string; color: string; values: number[] }

/** Lines over time, with a marker that follows the pointer. The names and values belong in a caption beside it. */
export function LineChart({ label, lines, at, ticks, thin, onSeek }: {
  label: string; lines: Line[]; at: number; ticks: (readonly [number, string])[]; thin?: boolean; onSeek: (index: number) => void
}) { // prettier-ignore
  const length = lines[0]!.values.length
  const all = lines.flatMap((l) => l.values)
  const stops = evenStops(Math.min(...all), Math.max(...all))
  const x = (i: number) => 26 + (i / (length - 1)) * 226
  const y = (v: number) => 100 - ((v - stops[0]!) / (stops[4]! - stops[0]!)) * 92
  const go = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const share = Math.min(1, Math.max(0, (((e.clientX - box.left) / box.width) * 256 - 26) / 226))
    onSeek(Math.round(share * (length - 1)))
  }
  return (
    <svg viewBox="0 0 256 114" className="w-full cursor-crosshair touch-pan-y" role="img" aria-label={label} onPointerDown={go} onPointerMove={(e) => e.buttons > 0 && go(e)}>
      {stops.map((s) => (
        <g key={s}>
          <path d={`M26 ${y(s)}H252`} stroke="var(--border)" />
          <text x="22" y={y(s)} fontSize="8" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{s.toLocaleString("en-GB")}</text>
        </g>
      ))}
      {ticks.map(([i, text], n) => <text key={text} x={x(i)} y="111" fontSize="8" textAnchor={n === 0 ? "start" : i === length - 1 ? "end" : "middle"} className="fill-muted-foreground">{text}</text>)}
      {[...lines].reverse().map((l) => <polyline key={l.name} points={l.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")} fill="none" stroke={l.color} strokeWidth={thin ? 1 : 2} strokeLinejoin="round" strokeLinecap="round" />)}
      <path d={`M${x(at)} 8V100`} stroke="var(--foreground)" strokeWidth="0.75" />
      {lines.map((l) => <circle key={l.name} cx={x(at)} cy={y(l.values[at]!)} r="3.5" fill={l.color} stroke="var(--card)" strokeWidth="1.5" />)}
    </svg>
  )
}

/** What each line is, and its value at the marker. */
export function LineKey({ lines, at, read }: { lines: Line[]; at: number; read: (value: number) => string }) {
  return lines.map((l) => (
    <span key={l.name} className="flex items-center gap-1.5">
      <span aria-hidden className="h-0.5 w-4" style={{ background: l.color }} />
      {l.name}<span className="ml-auto font-medium tabular-nums">{read(l.values[at]!)}</span>
    </span>
  ))
}
