import { cssGradient, type Scale } from '../lib/colors'

export function Legend({ scale, title, error, compact = false }: { scale: Scale; title: string; error: string; compact?: boolean }) {
  const mid = (scale.min + scale.max) / 2
  const unit = scale.unit ?? '°C'
  const d = unit === '°C' ? 1 : scale.max >= 10 ? 0 : 2
  return (
    <div className={`rounded-md bg-(--panel)/95 shadow-sm ring-1 ring-(--rule) ${compact ? 'p-2' : 'p-3'} max-w-[22rem]`} data-testid="legend">
      <p className="text-[13px] font-semibold text-(--ink)">{title}</p>
      {scale.cats ? (
        <ul className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs text-(--ink-2)">
          {scale.cats.map(c => (
            <li key={c.label} className="flex items-center gap-1.5">
              <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: `rgb(${c.rgb.join(',')})` }} aria-hidden />{c.label}
            </li>
          ))}
        </ul>
      ) : <>
        <div className="mt-1.5 h-3 rounded-sm" style={{ background: cssGradient(scale.kind) }} aria-hidden />
        <div className="mt-1 flex justify-between text-xs tabular-nums text-(--ink-2)">
          <span>{scale.min.toFixed(d)} {unit}</span>
          <span>{scale.kind === 'delta' ? '0' : mid.toFixed(d)}</span>
          <span>{scale.max.toFixed(d)} {unit}</span>
        </div>
      </>}
      {(scale.note || (scale.kind === 'delta' && !scale.cats)) && <p className="mt-1 text-xs text-(--ink-2)">{scale.note ?? 'Blue: cooler than today. Red: warmer.'}</p>}
      {error && <p className="mt-1.5 text-xs leading-snug text-(--ink-2)"><span className="font-medium text-(--ink)">Accuracy:</span> {error}</p>}
    </div>
  )
}
