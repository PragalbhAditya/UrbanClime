import { useId, useState } from "react"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { evenStops } from "@/features/studio/results"
import { useWidth } from "@/lib/use-width"
import { amount, apart, list, type Compared, type Measure } from "./compare"

/** No score and no winner: which goals count is the user's to say, and what follows from them is plain logic. */
export function Choice({ data, onGoals }: { data: Compared; onGoals: (goals: string[]) => void }) {
  const { designs, measures, goals } = data
  const names = Object.fromEntries(designs.map((d) => [d.id, d.name]))
  const possible = measures.filter((m) => m.better && (goals.includes(m.key) || m.values.every((v) => v !== null)))
  const wanted = possible.filter((m) => goals.includes(m.key))
  const judged = designs.filter((d) => d.beaten_by)
  return (
    <section className="grid gap-4" aria-labelledby="choice">
      <div className="grid gap-1">
        <h2 id="choice">Which to choose</h2>
        <p className="text-muted-foreground max-w-prose">Pick what matters to you. A design is out only when another one does at least as well on all of it and better on something. Differences under 1 % don't count.</p>
      </div>
      {possible.length === 0 ? (
        <p>Nothing is known for every design yet. Run a study for all of them, or enter prices.</p>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <fieldset className="grid gap-2">
            <legend className="mb-2 font-medium">What matters</legend>
            {possible.map(({ key, label }) => {
              const on = goals.includes(key)
              return (
                <label key={key} className="flex items-start gap-2">
                  <input type="checkbox" className="accent-primary mt-1 size-4 shrink-0" checked={on} disabled={on && goals.length === 1}
                    onChange={() => onGoals(on ? goals.filter((g) => g !== key) : [...goals, key])} />
                  {label}
                </label>
              )
            })}
          </fieldset>
          <div className="grid gap-6">
            <ul className="bg-card divide-y rounded-lg border">
              {designs.map((d) => (
                <li key={d.id} className="grid gap-0.5 px-4 py-3">
                  <span className="font-semibold">{d.name}</span>
                  <span>
                    {d.beaten_by === null
                      ? "Can't be judged yet, because a result is missing."
                      : d.beaten_by.length === 0
                        ? "None of the others beats it."
                        : `${list(d.beaten_by.map((id) => names[id]!))} ${d.beaten_by.length === 1 ? "does" : "do"} at least as well on every goal and better on one or more.`}
                  </span>
                  {d.limits.some((l) => l.kept === false) && <span className="text-destructive">It breaks a limit you set, so it can't beat another design.</span>}
                </li>
              ))}
            </ul>
            {judged.length > 2 && wanted.length > 1 && <Scatter data={data} goals={wanted} />}
          </div>
        </div>
      )}
    </section>
  )
}

const [HIGH, LEFT, BOTTOM, TOP, RIGHT] = [300, 60, 48, 18, 20]

function Scatter({ data, goals }: { data: Compared; goals: Measure[] }) {
  const [box, WIDE] = useWidth<HTMLElement>(520)
  const [picked, setPicked] = useState<[string, string]>(["", ""])
  const x = goals.find((g) => g.key === picked[0]) ?? goals[0]!
  const y = goals.find((g) => g.key === picked[1] && g !== x) ?? goals.find((g) => g !== x)!
  const [across, up] = [axis(x.values), axis(y.values)]
  const px = (v: number) => LEFT + across.at(v) * (WIDE - LEFT - RIGHT)
  const py = (v: number) => HIGH - BOTTOM - up.at(v) * (HIGH - BOTTOM - TOP)
  const corner = `${y.better === "less" ? "lower" : "upper"} ${x.better === "less" ? "left" : "right"}`
  const dots = data.designs.flatMap((d, i) => {
    const [a, b] = [x.values[i], y.values[i]]
    if (typeof a !== "number" || typeof b !== "number") return []
    const name = d.name.length > 28 ? `${d.name.slice(0, 27)}…` : d.name
    const [end, length] = [px(a) > 0.6 * WIDE, 6.5 * name.length] // about 6.5 px for each letter
    return [{ ...d, a, b, name, end, left: px(a) + (end ? -11 - length : 11), right: px(a) + (end ? -11 : 11 + length), y: py(b) + 4 }]
  })
  const heights = apart(dots)
  return (
    <figure ref={box} className="grid gap-3">
      <figcaption className="grid gap-3 sm:grid-cols-2">
        <Pick label="Up" goals={goals.filter((g) => g !== x)} value={y.key} onChange={(key) => setPicked([x.key, key])} />
        <Pick label="Across" goals={goals} value={x.key} onChange={(key) => setPicked([key, y.key])} />
      </figcaption>
      <svg viewBox={`0 0 ${WIDE} ${HIGH}`} className="bg-card w-full rounded-lg border" height={HIGH} role="img"
        aria-label={`${y.label} against ${x.label}. ${dots.map((d) => `${d.name}: ${amount(d.b, y.unit)}, ${amount(d.a, x.unit)}`).join(". ")}`}>
        {up.stops.map((v) => (
          <g key={v}>
            <line x1={LEFT} x2={WIDE - RIGHT} y1={py(v)} y2={py(v)} className="stroke-border" />
            <text x={LEFT - 8} y={py(v) + 4} textAnchor="end" className="fill-muted-foreground text-xs">{amount(v, "")}</text>
          </g>
        ))}
        {across.stops.map((v) => <text key={v} x={px(v)} y={HIGH - BOTTOM + 18} textAnchor="middle" className="fill-muted-foreground text-xs">{amount(v, "")}</text>)}
        <text x={(LEFT + WIDE - RIGHT) / 2} y={HIGH - 8} textAnchor="middle" className="fill-foreground text-xs">{x.unit}</text>
        <text x={14} y={(HIGH - BOTTOM + TOP) / 2} textAnchor="middle" transform={`rotate(-90 14 ${(HIGH - BOTTOM + TOP) / 2})`} className="fill-foreground text-xs">{y.unit}</text>
        {dots.map((d, i) => {
          const at = px(d.a)
          const out = !!d.beaten_by?.length
          return (
            <g key={d.id}>
              <title>{`${d.name}: ${amount(d.b, y.unit)}, ${amount(d.a, x.unit)}`}</title>
              <circle cx={at} cy={py(d.b)} r={14} fill="transparent" />
              <circle cx={at} cy={py(d.b)} r={5.5} strokeWidth={2} className={out ? "fill-card stroke-primary" : "fill-primary stroke-card"} />
              <text x={d.end ? d.right : d.left} y={heights[i]} textAnchor={d.end ? "end" : "start"} className="fill-foreground text-xs">{d.name}</text>
            </g>
          )
        })}
      </svg>
      <p className="text-muted-foreground text-sm">Better is towards the {corner}. A hollow dot is a design that another one beats on your goals.</p>
    </figure>
  )
}

/** A scale around the values. It needn't start at zero, because dots show differences, not sizes. */
function axis(values: (number | null)[]) {
  const known = values.filter((v) => v !== null)
  const [low, high] = [Math.min(...known), Math.max(...known)]
  const room = (high - low || Math.abs(high) || 1) * 0.15
  const [from, to] = [low < 0 ? low - room : Math.max(0, low - room), high + room]
  return { at: (v: number) => (v - from) / (to - from), stops: evenStops(from, to).filter((s) => s >= from && s <= to) }
}

function Pick({ label, goals, value, onChange }: { label: string; goals: Measure[]; value: string; onChange: (key: string) => void }) {
  const id = useId()
  return (
    <div className="grid min-w-0 gap-1">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect id={id} className="w-full" value={value} onChange={(e) => onChange(e.target.value)}>
        {goals.map((g) => <NativeSelectOption key={g.key} value={g.key}>{g.label}</NativeSelectOption>)}
      </NativeSelect>
    </div>
  )
}
