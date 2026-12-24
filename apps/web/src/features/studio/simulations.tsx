import { useState } from "react"
import { Button } from "@/components/ui/button"
import { clock } from "@/lib/sun"
import { timeAgo } from "@/lib/format"
import { call, http, type Schemas } from "@/services/api"
import { isActive, useAction } from "@/services/queries"
import { frameName, SUN_RAMP, VALIDATION, VARIABLES, type Result, type SurfaceFile } from "./results"
import { useSun } from "./store"

export type Job = Schemas["SimulationOut"]

const STATUS: Record<Job["status"], string> = { queued: "Waiting", validating: "Checking", running: "Running", completed: "Finished", failed: "Failed", cancelled: "Cancelled" } // prettier-ignore
const KINDS: Record<string, string> = { ground: "Ground", roof: "Roofs", wall: "Walls" }

type SolarFrame = { label: string; possible_h: number; ground_mean_h?: number; roof_mean_h?: number; wall_mean_h?: number; ground_shade: { time: string; shaded_percent: number }[] } // prettier-ignore

/** "21 Jun 2026", or how many dates there are. */
function subject(job: Job) {
  const dates = (job.settings.dates ?? []) as string[]
  return dates.length === 1 ? frameName(dates[0]!) : `${dates.length} dates in ${dates[0]?.slice(0, 4)}`
}

export function JobList({ project, jobs, canRun, engineOn }: { project: string; jobs: Job[] | undefined; canRun: boolean; engineOn: boolean }) {
  const shown = useSun((s) => s.shown)
  const path = (id: string) => ({ params: { path: { project_id: project, job_id: id } } })
  const cancel = useAction((id: string) => call(http.POST("/api/v1/projects/{project_id}/simulations/{job_id}/cancel", path(id))), "Simulation cancelled")
  const retry = useAction((id: string) => call(http.POST("/api/v1/projects/{project_id}/simulations/{job_id}/retry", path(id))), "Simulation started again")
  if (!jobs?.length) return null
  return (
    <section aria-labelledby="simulations" className="grid gap-2 border-t pt-4">
      <h2 id="simulations">Simulations</h2>
      {!engineOn && jobs.some((j) => isActive(j.status)) && <p className="text-sm">The simulation worker isn't running, so these wait until it is.</p>}
      <ul className="divide-y">
        {jobs.map((job) => (
          <li key={job.id} className="grid gap-1.5 py-2.5">
            <div className="flex items-start justify-between gap-2">
              <span className="grid">
                <span className="font-medium">{subject(job)}</span>
                <span className="text-muted-foreground text-sm">Version {job.design_revision}, {String(job.settings.cell_m)} m cells, {timeAgo(job.created_at)}</span>
              </span>
              {job.status === "completed" && (
                <Button variant="outline" size="sm" aria-pressed={shown?.job === job.id} onClick={() => useSun.setState({ shown: shown?.job === job.id ? null : { job: job.id, frame: 0 } })}>
                  {shown?.job === job.id ? "Hide" : "Show"}<span className="sr-only"> {subject(job)}, version {job.design_revision}</span>
                </Button>
              )}
              {canRun && isActive(job.status) && <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate(job.id)}>Cancel</Button>}
              {canRun && (job.status === "failed" || job.status === "cancelled") && <Button variant="outline" size="sm" disabled={retry.isPending} onClick={() => retry.mutate(job.id)}>Run again</Button>}
            </div>
            {job.status !== "completed" && <span className="text-sm" role="status">{STATUS[job.status]}{job.status === "running" && `, ${Math.round(job.progress * 100)}%`}</span>}
            {isActive(job.status) && <progress className="accent-primary h-1.5 w-full" aria-label="Progress" max={1} value={job.progress} />}
            {job.error && <span className="text-destructive text-sm">{job.error}</span>}
            {shown?.job === job.id && job.status === "completed" && <Details project={project} job={job} frame={shown.frame} />}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Details({ project, job, frame }: { project: string; job: Job; frame: number }) {
  const frames = (job.summary.frames ?? []) as SolarFrame[]
  const { opacity, hidden } = useSun()
  const now = frames[frame]
  if (!now) return null
  const means = (["ground", "roof", "wall"] as const).filter((kind) => now[`${kind}_mean_h`] !== undefined)
  return (
    <div className="grid gap-3 pt-1 text-sm">
      {frames.length > 1 && (
        <div role="group" aria-label="Date shown" className="flex flex-wrap gap-1">
          {frames.map((f, i) => (
            <Button key={f.label} variant="outline" size="xs" aria-pressed={i === frame} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground"
              onClick={() => useSun.setState({ shown: { job: job.id, frame: i }, day: f.label })}>
              {frameName(f.label)}
            </Button>
          ))}
        </div>
      )}
      <table className="w-full">
        <caption className="text-muted-foreground pb-1 text-left">Average, out of {now.possible_h.toFixed(1)} possible hours</caption>
        <tbody>
          {means.map((kind) => (
            <tr key={kind}>
              <th scope="row" className="py-0.5 text-left font-normal">
                <label className="flex items-center gap-2">
                  <input type="checkbox" className="accent-primary" checked={!hidden.includes(kind)} onChange={(e) => useSun.setState({ hidden: e.target.checked ? hidden.filter((k) => k !== kind) : [...hidden, kind] })} />
                  {KINDS[kind]}
                </label>
              </th>
              <td className="text-right font-medium tabular-nums">{now[`${kind}_mean_h`]!.toFixed(1)} h</td>
            </tr>
          ))}
        </tbody>
      </table>
      <label className="grid grid-cols-[auto_1fr] items-center gap-3">
        Strength
        <input type="range" className="accent-primary" min={0.2} max={1} step={0.05} value={opacity} onChange={(e) => useSun.setState({ opacity: Number(e.target.value) })} />
      </label>
      {now.ground_shade.length > 0 && <ShadeChart points={now.ground_shade} />}
      {job.warnings.length > 0 && <ul className="border-input grid gap-1 rounded-md border p-2">{job.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      <details>
        <summary className="cursor-pointer">Method and source</summary>
        <div className="text-muted-foreground grid gap-1.5 pt-1.5">
          <p>{job.engine_name} {job.engine_version}. {VALIDATION[job.validation]}.</p>
          <ul className="list-disc pl-4">{job.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
          <p>Sampled every {String(job.settings.step_minutes)} minutes from version {job.design_revision}.</p>
        </div>
      </details>
      <a className="text-primary justify-self-start hover:underline" href={`/api/v1/projects/${project}/simulations/${job.id}/outputs/direct_sun_hours.csv`} download>Download as CSV</a>
    </div>
  )
}

const minutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3))

/** How much of the ground is in shade through the day. It follows the time slider. */
function ShadeChart({ points }: { points: { time: string; shaded_percent: number }[] }) {
  const minute = useSun((s) => s.minute)
  const [first, last] = [minutes(points[0]!.time), minutes(points.at(-1)!.time)]
  const x = (at: number) => 24 + ((at - first) / Math.max(1, last - first)) * 196
  const y = (percent: number) => 76 - percent * 0.68
  const nearest = points.reduce((best, p) => (Math.abs(minutes(p.time) - minute) < Math.abs(minutes(best.time) - minute) ? p : best))
  const inDay = minute >= first - 10 && minute <= last + 10
  const hourly = points.filter((p, i) => i === 0 || p.time.slice(0, 2) !== points[i - 1]!.time.slice(0, 2))
  return (
    <figure className="grid gap-1">
      <figcaption>
        Ground in shade{inDay && <>: <span className="font-medium tabular-nums">{Math.round(nearest.shaded_percent)}%</span> at {nearest.time}</>}
      </figcaption>
      <svg viewBox="0 0 228 92" className="w-full cursor-crosshair" role="img" aria-label="Share of the ground in shade through the day"
        onPointerMove={(e) => {
          if (e.pointerType === "mouse" && !e.buttons) return
          seek(e)
        }}
        onPointerDown={seek}
      >
        {[0, 50, 100].map((p) => (
          <g key={p}>
            <path d={`M24 ${y(p)}H220`} stroke="var(--border)" />
            <text x="20" y={y(p)} fontSize="8" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{p}%</text>
          </g>
        ))}
        {[first, (first + last) / 2, last].map((at, i) => <text key={i} x={x(at)} y="87" fontSize="8" textAnchor={(["start", "middle", "end"] as const)[i]} className="fill-muted-foreground">{clock(at)}</text>)}
        <polyline points={points.map((p) => `${x(minutes(p.time)).toFixed(1)},${y(p.shaded_percent).toFixed(1)}`).join(" ")} fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        {inDay && (
          <>
            <path d={`M${x(minutes(nearest.time))} 8V76`} stroke="var(--muted-foreground)" />
            <circle cx={x(minutes(nearest.time))} cy={y(nearest.shaded_percent)} r="4" fill="var(--primary)" stroke="var(--card)" strokeWidth="2" />
          </>
        )}
      </svg>
      <details>
        <summary className="text-muted-foreground cursor-pointer">As a table</summary>
        <table className="w-full"><tbody>{hourly.map((p) => <tr key={p.time}><th scope="row" className="text-left font-normal tabular-nums">{p.time}</th><td className="text-right tabular-nums">{p.shaded_percent.toFixed(0)}%</td></tr>)}</tbody></table>
      </details>
    </figure>
  )
  function seek(e: React.PointerEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect()
    const share = (((e.clientX - box.left) / box.width) * 228 - 24) / 196
    useSun.setState({ minute: Math.round(first + Math.min(1, Math.max(0, share)) * (last - first)), playing: false })
  }
}

const GRADIENT = `linear-gradient(to right, ${SUN_RAMP.map((c) => `rgb(${c.join(" ")})`).join(", ")})`

/** Always beside the colours: what is shown, its unit, when, how finely and where it came from. */
export function Legend({ job, file, result, stale }: { job: Job; file: SurfaceFile; result: Result; stale: boolean }) {
  const [open, setOpen] = useState(window.innerWidth >= 640) // a phone needs the room
  const variable = VARIABLES[file.variable]!
  const ticks = [0, result.top / 2, result.top]
  return (
    <figure aria-labelledby="legend" className="bg-card/95 absolute bottom-3 left-3 grid w-72 max-w-[calc(100%-1.5rem)] gap-1.5 rounded-md border p-3 text-sm">
      <div className="flex items-baseline justify-between gap-2">
        <figcaption id="legend" className="text-base font-medium">{variable.title}</figcaption>
        <button type="button" className="text-primary hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Less" : "More"}</button>
      </div>
      <div className="h-3 rounded-sm border" style={{ background: GRADIENT }} />
      <div className="flex justify-between tabular-nums">{ticks.map((t) => <span key={t}>{Number.isInteger(t) ? t : t.toFixed(1)}</span>)}</div>
      <p>{variable.unit}, {frameName(file.frames[result.frame]!)}, {String(job.settings.cell_m)} m cells</p>
      <p className="text-muted-foreground">{job.engine_name} {job.engine_version}</p>
      {open && (
        <>
          <p className="text-muted-foreground">Calculated from version {job.design_revision} of the design</p>
          <p className="text-muted-foreground">{variable.not}</p>
        </>
      )}
      {stale && <p className="border-destructive border-l-2 pl-2 font-medium">The design has changed since this was calculated.</p>}
    </figure>
  )
}
