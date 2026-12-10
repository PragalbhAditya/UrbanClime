/** Small SVG charts (no chart library): observed-vs-model scatter with 1:1 line, bias by hour, SHAP bars. */
export function Scatter({ points, label }: { points: [number, number][]; label: string }) {
  if (!points.length) return null
  const vals = points.flat()
  const lo = Math.floor(Math.min(...vals)), hi = Math.ceil(Math.max(...vals))
  const W = 280, H = 280, m = 36
  const x = (v: number) => m + ((v - lo) / (hi - lo || 1)) * (W - m - 10)
  const y = (v: number) => H - m - ((v - lo) / (hi - lo || 1)) * (H - m - 10)
  const ticks = [lo, (lo + hi) / 2, hi]
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="uc-chart w-full max-w-[280px]" role="img" aria-label={`${label}: observed versus model with 1:1 line`}>
        <line x1={x(lo)} y1={y(lo)} x2={x(hi)} y2={y(hi)} stroke="#1F2433" strokeDasharray="4 3" />
        {points.slice(0, 1500).map(([o, mo], i) => <circle key={i} cx={x(o)} cy={y(mo)} r={1.8} fill="#2F6690" fillOpacity={0.45} />)}
        <line x1={m} y1={H - m} x2={W - 10} y2={H - m} stroke="#8A93A3" />
        <line x1={m} y1={10} x2={m} y2={H - m} stroke="#8A93A3" />
        {ticks.map(t => <text key={`x${t}`} x={x(t)} y={H - m + 14} fontSize="10" textAnchor="middle" fill="#3D4456">{t.toFixed(0)}</text>)}
        {ticks.map(t => <text key={`y${t}`} x={m - 5} y={y(t) + 3} fontSize="10" textAnchor="end" fill="#3D4456">{t.toFixed(0)}</text>)}
        <text x={(W + m) / 2} y={H - 4} fontSize="11" textAnchor="middle" fill="#1F2433">Observed °C</text>
        <text x={11} y={(H - m) / 2} fontSize="11" textAnchor="middle" fill="#1F2433" transform={`rotate(-90 11 ${(H - m) / 2})`}>Model °C</text>
      </svg>
      <figcaption className="text-xs text-(--ink-2)">{label}. Dashed line: perfect agreement.</figcaption>
    </figure>
  )
}

export function BiasByHour({ rows }: { rows: { hour: number; bias: number }[] }) {
  if (!rows.length) return null
  const W = 300, H = 140, m = 26
  const max = Math.max(1, ...rows.map(r => Math.abs(r.bias)))
  const bw = (W - m - 6) / 24
  const y0 = (H - 18) / 2
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="uc-chart w-full max-w-[300px]" role="img" aria-label="Model minus observed bias by hour of day">
        <line x1={m} y1={y0} x2={W - 4} y2={y0} stroke="#8A93A3" />
        {rows.map(r => {
          const h = (Math.abs(r.bias) / max) * (y0 - 6)
          return <rect key={r.hour} x={m + r.hour * bw + 1} width={bw - 2} y={r.bias >= 0 ? y0 - h : y0} height={h} fill={r.bias >= 0 ? '#B2182B' : '#2166AC'} />
        })}
        {[0, 6, 12, 18, 23].map(h => <text key={h} x={m + h * bw + bw / 2} y={H - 4} fontSize="10" textAnchor="middle" fill="#3D4456">{h}</text>)}
        <text x={m - 4} y={12} fontSize="10" textAnchor="end" fill="#3D4456">+{max.toFixed(1)}</text>
        <text x={m - 4} y={H - 22} fontSize="10" textAnchor="end" fill="#3D4456">−{max.toFixed(1)}</text>
      </svg>
      <figcaption className="text-xs text-(--ink-2)">Bias by hour (model − observed, °C). Red: model too warm.</figcaption>
    </figure>
  )
}

export function ShapBars({ rows }: { rows: { feature: string; mean_abs: number }[] }) {
  if (!rows.length) return null
  const max = Math.max(...rows.map(r => r.mean_abs)) || 1
  return (
    <ul className="space-y-1 text-sm">
      {rows.slice(0, 10).map(r => (
        <li key={r.feature} className="grid grid-cols-[9rem_1fr_3.5rem] items-center gap-2">
          <span className="truncate">{r.feature.replace(/_/g, ' ')}</span>
          <span className="h-2.5 rounded-sm bg-(--river)" style={{ width: `${(r.mean_abs / max) * 100}%` }} aria-hidden />
          <span className="text-right tabular-nums text-(--ink-2)">{r.mean_abs.toFixed(2)} °C</span>
        </li>
      ))}
    </ul>
  )
}
