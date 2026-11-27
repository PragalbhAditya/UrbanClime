import { cssGradient, type Scale } from '../lib/colors'

export function Legend({ scale, title, error, compact = false }: { scale: Scale; title: string; error: string; compact?: boolean }) {
  const mid = (scale.min + scale.max) / 2
  return (
    <div className={`rounded-md bg-white/95 shadow-sm ring-1 ring-[#D5D9E0] ${compact ? 'p-2' : 'p-3'} max-w-[22rem]`} data-testid="legend">
      <p className="text-[13px] font-semibold text-[#1F2433]">{title}</p>
      <div className="mt-1.5 h-3 rounded-sm" style={{ background: cssGradient(scale.kind) }} aria-hidden />
      <div className="mt-1 flex justify-between text-xs tabular-nums text-[#3D4456]">
        <span>{scale.min.toFixed(1)} °C</span>
        <span>{scale.kind === 'delta' ? '0' : mid.toFixed(1)}</span>
        <span>{scale.max.toFixed(1)} °C</span>
      </div>
      {scale.kind === 'delta' && <p className="mt-1 text-xs text-[#3D4456]">Blue: cooler than today. Red: warmer.</p>}
      <p className="mt-1.5 text-xs leading-snug text-[#3D4456]"><span className="font-medium text-[#1F2433]">Error:</span> {error}</p>
    </div>
  )
}
