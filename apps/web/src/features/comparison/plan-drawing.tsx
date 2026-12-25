import { corners, toSite, type Scene, type XY } from "@/features/studio/plan"

const GROUND: Record<string, string> = {
  lawn: "#cfe0c6", garden: "#bcd5b2", water: "#bcd6e2", pool: "#bcd6e2", road: "#c9cfd0", driveway: "#c9cfd0", parking: "#c9cfd0",
} // prettier-ignore

/** A small plan of a design, north up. */
export function PlanDrawing({ scene, plot, name }: { scene: Scene; plot: XY[][]; name: string }) {
  const rooms = scene.buildings.flatMap((b) =>
    b.storeys.filter((s) => s.level === 0).flatMap((s) => s.rooms.map((r) => ({ id: r.id, points: corners(r).map((p) => toSite(b, p)) }))),
  )
  const seen = [...plot.flat(), ...rooms.flatMap((r) => r.points)]
  if (seen.length === 0) return <div className="text-muted-foreground grid h-28 place-items-center rounded border border-dashed text-sm">Nothing drawn yet</div>
  const [xs, ys] = [seen.map((p) => p[0]), seen.map((p) => p[1])]
  const [west, south] = [Math.min(...xs), Math.min(...ys)]
  const [wide, deep] = [Math.max(...xs) - west, Math.max(...ys) - south]
  const edge = 0.04 * Math.max(wide, deep)
  const line = (points: XY[]) => points.map(([x, y]) => `${x},${-y}`).join(" ")
  return (
    <svg role="img" aria-label={`Plan of ${name}`} className="h-28 w-full"
      viewBox={`${west - edge} ${-(south + deep) - edge} ${wide + 2 * edge} ${deep + 2 * edge}`}>
      {plot.map((ring, i) => <polygon key={i} points={line(ring)} fill="#eef2f0" stroke="#84939a" strokeWidth={1.25} vectorEffect="non-scaling-stroke" />)}
      {scene.objects.map((o) => {
        if (o.shape === "tree") return <circle key={o.id} cx={o.position[0]} cy={-o.position[1]} r={o.crown_m / 2} fill="#7fa77f" fillOpacity={0.75} />
        if (o.shape === "area") return <polygon key={o.id} points={line(o.points as XY[])} fill={GROUND[o.kind] ?? "#dfe3e0"} />
        if (o.shape === "strip") return <polyline key={o.id} points={line(o.points as XY[])} fill="none" stroke={GROUND[o.kind] ?? "#a9b2b0"} strokeWidth={o.width_m} />
        const [x, y] = o.position
        return <rect key={o.id} x={x - o.length_m / 2} y={-y - o.width_m / 2} width={o.length_m} height={o.width_m} transform={`rotate(${-o.rotation_deg} ${x} ${-y})`} fill="#a9b2b0" />
      })}
      {rooms.map((r) => <polygon key={r.id} points={line(r.points)} fill="#ffffff" stroke="#0f5c63" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />)}
    </svg>
  )
}
