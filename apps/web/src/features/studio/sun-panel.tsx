import { Pause, Play } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { clock, sunAt, sunTimes, wallTime } from "@/lib/sun"
import { compass } from "@/lib/units"
import type { Schemas } from "@/services/api"
import { DaylightForm } from "./daylight-panel"
import { SelectField } from "./fields"
import { HeatForm } from "./heat-panel"
import { OutdoorForm } from "./outdoor-panel"
import { useRun, type RunProps } from "./run"
import { JobList, type Job } from "./simulations"
import { useStudio, useSun, type Study } from "./store"

const SEASONS = [["-03-20", "20 Mar", "March equinox"], ["-06-21", "21 Jun", "June solstice"], ["-09-22", "22 Sep", "September equinox"], ["-12-21", "21 Dec", "December solstice"]] as const // prettier-ignore

type Place = { zone: string; latitude: number; longitude: number }
function usePlace(zone: string): Place {
  const { latitude, longitude } = useStudio((s) => s.scene.origin)
  return { zone, latitude, longitude }
}

type Props = RunProps & { zone: string; canRun: boolean; jobs: Job[] | undefined; engines: Record<string, boolean> | undefined; hours: Schemas["LibraryOut"]["hours"] }

const STUDIES: [Study, string][] = [["sun", "Sun and shade"], ["daylight", "Daylight in rooms"], ["heat", "Heat in rooms"], ["outdoor", "Heat outdoors"]]

/** Everything that can be worked out about this design. One kind of study is open at a time. */
export function AnalysisPanel({ zone, canRun, jobs, engines, hours, ...run }: Props) {
  const study = useSun((s) => s.study)
  return (
    <section aria-label="Analysis" className="grid gap-5">
      <SelectField label="Study" value={study} onChange={(study) => useSun.setState({ study })} options={STUDIES} />
      <SunToday zone={zone} />
      {canRun && study === "sun" && <SunForm {...run} />}
      {canRun && study === "daylight" && <DaylightForm {...run} />}
      {canRun && study === "heat" && <HeatForm {...run} usual={hours} />}
      {canRun && study === "outdoor" && <OutdoorForm {...run} />}
      <JobList project={run.project} jobs={jobs} canRun={canRun} engines={engines} />
    </section>
  )
}

function SunToday({ zone }: { zone: string }) {
  const place = usePlace(zone)
  const { day } = useSun()
  const year = day.slice(0, 4)
  const { rise, set } = useMemo(() => sunTimes(day, place.zone, place.latitude, place.longitude), [day, place.zone, place.latitude, place.longitude])
  return (
    <div className="grid gap-3">
      <div className="grid gap-1">
        <Label htmlFor="sun-day" className="text-muted-foreground text-[0.8125rem] font-normal">Date</Label>
        <Input id="sun-day" type="date" className="h-8" value={day} onChange={(e) => e.target.value && useSun.setState({ day: e.target.value })} onKeyDown={(e) => e.stopPropagation()} />
      </div>
      <div className="flex flex-wrap gap-1" role="group" aria-label="Seasons">
        {SEASONS.map(([end, label, title]) => (
          <Button key={end} variant="outline" size="xs" title={title} aria-pressed={day === year + end} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground" onClick={() => useSun.setState({ day: year + end })}>
            {label}
          </Button>
        ))}
      </div>
      <SunDiagram place={place} />
      <p>
        {rise !== null && set !== null ? `Sunrise ${clock(rise)}, sunset ${clock(set)}` : "The sun doesn't rise or set on this day"}
        <span className="text-muted-foreground block text-sm">{zone.replaceAll("_", " ")} time</span>
      </p>
    </div>
  )
}

function SunForm(props: RunProps) {
  const day = useSun((s) => s.day)
  const [days, setDays] = useState<"one" | "seasons">("one")
  const [cell, setCell] = useState("1")
  const [margin, setMargin] = useState("0")
  const [around, setAround] = useState(true)
  const run = useRun(props)
  const start = () =>
    run.mutate({
      engine: "solar",
      dates: days === "one" ? [day] : SEASONS.map(([end]) => day.slice(0, 4) + end),
      step_minutes: 10,
      cell_m: Number(cell),
      ground_margin_m: Number(margin),
      include_surroundings: around,
    })
  return (
    <form className="grid gap-3 border-t pt-4" onSubmit={(e) => (e.preventDefault(), start())}>
      <div>
        <h2>Hours of direct sun</h2>
        <p className="text-muted-foreground text-sm">Counts how long the ground, roofs and outside walls can see the sun. The shadows on screen are only a picture.</p>
      </div>
      <SelectField label="Days" value={days} onChange={setDays} options={[["one", "The date above"], ["seasons", "Both solstices and equinoxes"]]} />
      <div className="grid grid-cols-2 gap-3">
        <SelectField label="Detail" value={cell} onChange={setCell} options={[["0.25", "0.25 m cells"], ["0.5", "0.5 m cells"], ["1", "1 m cells"], ["2", "2 m cells"], ["5", "5 m cells"]]} />
        <SelectField label="Ground" value={margin} onChange={setMargin} options={[["0", "The plot"], ["10", "10 m beyond it"], ["25", "25 m beyond it"]]} />
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" className="accent-primary" checked={around} onChange={(e) => setAround(e.target.checked)} />
        Include shadows from nearby buildings
      </label>
      <Button type="submit" disabled={run.isPending} className="justify-self-start">{run.isPending ? "Starting" : props.dirty ? "Save and calculate" : "Calculate"}</Button>
      <ErrorMessage error={run.error} />
    </form>
  )
}

/** Like a site plan: north at the top, the middle is overhead, the edge is the horizon. */
const spot = ({ altitude, azimuth }: { altitude: number; azimuth: number }) => {
  const [radius, angle] = [((90 - altitude) / 90) * 100, (azimuth * Math.PI) / 180]
  return [radius * Math.sin(angle), -radius * Math.cos(angle)] as const
}

function SunDiagram({ place }: { place: Place }) {
  const { zone, latitude, longitude } = place
  const { day, minute } = useSun()
  const year = day.slice(0, 4)
  const path = useMemo(() => (date: string) => {
    let line = ""
    let up = false
    const start = wallTime(date, 0, zone).getTime()
    for (let at = 0; at <= 1440; at += 10) {
      const sun = sunAt(new Date(start + at * 60_000), latitude, longitude)
      if (sun.altitude > 0) line += `${up ? "L" : "M"}${spot(sun).map((n) => n.toFixed(1)).join(" ")}`
      up = sun.altitude > 0
    }
    return line
  }, [zone, latitude, longitude])
  const seasons = useMemo(() => SEASONS.filter((_, i) => i !== 2).map(([end]) => path(year + end)), [path, year])
  const chosen = useMemo(() => path(day), [path, day])
  const hours = useMemo(
    () => Array.from({ length: 24 }, (_, hour) => ({ hour, ...sunAt(wallTime(day, hour * 60, zone), latitude, longitude) })).filter((s) => s.altitude > 0),
    [day, zone, latitude, longitude],
  )
  const now = sunAt(wallTime(day, minute, zone), latitude, longitude)
  return (
    <svg viewBox="-118 -118 236 236" className="w-full max-w-64 justify-self-center" role="img" aria-label="The sun's path across the sky, seen from above">
      <g fill="none" stroke="var(--border)">
        <circle r="100" fill="var(--background)" />
        <circle r="66.7" /><circle r="33.3" />
        <path d="M0-100V100M-100 0H100" />
      </g>
      <g fill="none" stroke="var(--input)">{seasons.map((d, i) => <path key={i} d={d} />)}</g>
      <path d={chosen} fill="none" className="stroke-sun" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <g className="fill-foreground" fontSize="8" textAnchor="middle" dominantBaseline="central">
        {hours.map((s) => {
          const [x, y] = spot(s)
          return (
            <g key={s.hour}>
              <circle cx={x} cy={y} r="1.6" />
              {s.hour % 3 === 0 && <text x={x} y={y - 7} stroke="var(--background)" strokeWidth="2.5" paintOrder="stroke">{s.hour}</text>}
            </g>
          )
        })}
      </g>
      {now.altitude > 0 && <circle cx={spot(now)[0]} cy={spot(now)[1]} r="6" className="fill-sun stroke-foreground" strokeWidth="1.5" />}
      <g className="fill-muted-foreground" fontSize="9" textAnchor="middle" dominantBaseline="central">
        <text y="-109">N</text><text x="109">E</text><text y="109">S</text><text x="-109">W</text>
      </g>
    </svg>
  )
}

/** The bar under the 3D view: drag through the day, or play it. Indoors the night counts too. */
export function Timeline({ zone, night }: { zone: string; night: boolean }) {
  const place = usePlace(zone)
  const { day, minute, playing } = useSun()
  const sun = sunAt(wallTime(day, minute, zone), place.latitude, place.longitude)
  const { rise, set } = useMemo(() => sunTimes(day, place.zone, place.latitude, place.longitude), [day, place.zone, place.latitude, place.longitude])
  useEffect(() => {
    if (!playing) return
    let frame = 0
    let last: number | null = null // a frame's time is when it began, which can be before this
    let at = useSun.getState().minute
    const step = (now: number) => {
      at += ((now - (last ?? now)) / 1000) * 90 // an hour and a half each second
      last = now
      const [first, end] = night ? [0, 1439] : [rise ?? 0, set ?? 1439]
      if (at < first || at > end) at = first
      useSun.setState({ minute: Math.floor(at) })
      frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [playing, rise, set, night])
  const place100 = (at: number) => `calc(8px + (100% - 16px) * ${at / 1439})` // the thumb is 16 px wide
  const where = sun.altitude > 0 ? `${Math.round(sun.altitude)}° high, in the ${compass(sun.azimuth)}` : "The sun is down"
  return (
    <div className="bg-card flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-3 py-1.5">
      <Button variant="ghost" size="icon" aria-label={playing ? "Pause" : "Play the day"} onClick={() => useSun.setState({ playing: !playing })}>
        {playing ? <Pause aria-hidden /> : <Play aria-hidden />}
      </Button>
      <span className="w-12 text-lg font-semibold tabular-nums">{clock(minute)}</span>
      <div className="relative min-w-40 flex-1">
        {rise !== null && set !== null && <div aria-hidden className="bg-sun absolute -bottom-0.5 h-1 rounded-full" style={{ left: place100(rise), right: `calc(100% - ${place100(set)})` }} />}
        <input type="range" aria-label="Time of day" aria-valuetext={`${clock(minute)}, ${where}`} className="accent-primary block w-full" min={0} max={1439} step={1} value={minute}
          onChange={(e) => useSun.setState({ minute: Number(e.target.value), playing: false })} />
      </div>
      <span className="text-muted-foreground w-52 text-sm">{where}</span>
    </div>
  )
}
