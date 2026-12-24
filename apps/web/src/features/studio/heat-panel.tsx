import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { clock } from "@/lib/sun"
import type { Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { NumberField, SelectField } from "./fields"
import { find } from "./model"
import { USES } from "./properties"
import { evenStops, hourOf, startOf, VARIABLES, type RoomFile } from "./results"
import { useRun, type RunProps } from "./run"
import type { Job } from "./simulations"
import { useStudio, useSun } from "./store"
import { WeatherPicker } from "./weather-picker"

type Hours = Schemas["LibraryOut"]["hours"]

const BETWEEN = [["people", 0, "People from"], ["people", 1, "People to"], ["lights", 0, "Lights from"], ["lights", 1, "Lights to"]] as const // prettier-ignore

export function HeatForm({ usual, ...props }: RunProps & { usual: Hours }) {
  const scene = useStudio((s) => s.scene)
  const [weather, setWeather] = useState("")
  const [changed, setChanged] = useState<Hours>({})
  const [settings, setSettings] = useState({
    windows_ach: 5 as number | null, too_hot_c: 30, closed: "weekend" as const, hvac_hours: "in_use" as const,
    cooling_cop: 3, heating_cop: 1, terrain: "suburbs" as const, ground_reflectance: 0.2, include_surroundings: true,
  } as Omit<Schemas["EnergySettings"], "engine" | "weather_id" | "hours">) // prettier-ignore
  const change = (more: Partial<typeof settings>) => setSettings({ ...settings, ...more })
  const run = useRun(props)
  const rooms = scene.buildings.flatMap((b) => b.storeys.flatMap((s) => s.rooms))
  if (rooms.length === 0) return <p className="border-t pt-4">Draw a room first. Heat is calculated room by room.</p>
  const uses = USES.filter(([use]) => rooms.some((r) => (r.use ?? "other") === use))
  const hours = Object.fromEntries(uses.map(([use]) => [use, changed[use!] ?? usual[use!]!]))
  const machines = rooms.some((r) => r.hvac.cooling_setpoint_c != null || r.hvac.heating_setpoint_c != null)
  return (
    <form className="grid gap-3 border-t pt-4" onSubmit={(e) => (e.preventDefault(), run.mutate({ engine: "energy", weather_id: weather, hours, ...settings } as Schemas["EnergySettings"]))}>
      <div>
        <h2>Heat in rooms</h2>
        <p className="text-muted-foreground text-sm">Follows every room through a year, hour by hour: sun, weather, walls, people, lights and machines.</p>
      </div>
      <WeatherPicker project={props.project} value={weather} onChange={setWeather} />
      <SelectField label="Windows" value={String(settings.windows_ach ?? "")} onChange={(v) => change({ windows_ach: v ? Number(v) : null })}
        options={[["2", "Open a little when it's cooler outside"], ["5", "Open when it's cooler outside"], ["15", "Open wide when it's cooler outside"], ["", "Stay closed"]]}
        hint={settings.windows_ach ? `${settings.windows_ach} air changes an hour, while the room is in use and has no cooling.` : undefined} />
      <NumberField label="Too hot above" unit="°C" value={settings.too_hot_c ?? 30} min={20} max={45} onCommit={(too_hot_c) => change({ too_hot_c })} />
      <details>
        <summary className="cursor-pointer text-sm">When rooms are in use</summary>
        <div className="grid gap-4 pt-2">
          <p className="text-muted-foreground text-sm">Our own starting values, on a 24-hour clock. From 21 to 7 runs through the night. Equipment runs while people are there.</p>
          {uses.map(([use, label]) => {
            const now = hours[use!]!
            const set = (more: Partial<typeof now>) => setChanged({ ...changed, [use!]: { ...now, ...more } })
            return (
              <div key={use} role="group" aria-label={label} className="grid grid-cols-2 gap-x-3 gap-y-2">
                <span className="col-span-2 font-medium">{label}</span>
                {BETWEEN.map(([who, end, name]) => (
                  <NumberField key={name} label={name} value={now[who][end]!} min={0} max={24} onCommit={(v) => set({ [who]: now[who].map((old, i) => (i === end ? Math.round(v) : old)) })} />
                ))}
                <label className="col-span-2 flex items-center gap-2">
                  <input type="checkbox" className="accent-primary" checked={now.every_day} onChange={(e) => set({ every_day: e.target.checked })} />
                  Used every day
                </label>
              </div>
            )
          })}
          {Object.values(hours).some((h) => !h.every_day) && (
            <SelectField label="Days off" value={settings.closed!} onChange={(closed) => change({ closed })} options={[["weekend", "Saturday and Sunday"], ["sunday", "Sunday"], ["never", "None"]]} />
          )}
        </div>
      </details>
      <details>
        <summary className="cursor-pointer text-sm">Machines and site</summary>
        <div className="grid gap-3 pt-2">
          <SelectField label="Heating and cooling run" value={settings.hvac_hours!} onChange={(hvac_hours) => change({ hvac_hours })} options={[["in_use", "While rooms are in use"], ["always", "Day and night"]]} />
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Cooling, COP" value={settings.cooling_cop ?? 3} min={1} max={10} onCommit={(cooling_cop) => change({ cooling_cop })} />
            <NumberField label="Heating, COP" value={settings.heating_cop ?? 1} min={0.5} max={10} onCommit={(heating_cop) => change({ heating_cop })} />
          </div>
          <p className="text-muted-foreground text-sm">COP is the heat moved for each unit of electricity. Your machine's data sheet gives it.</p>
          <SelectField label="Around the site" value={settings.terrain!} onChange={(terrain) => change({ terrain })} options={[["country", "Open country"], ["suburbs", "Suburbs or a small town"], ["city", "City centre"]]} />
          <NumberField label="Light reflected by the ground" unit="%" value={Math.round((settings.ground_reflectance ?? 0.2) * 100)} min={0} max={95} onCommit={(v) => change({ ground_reflectance: v / 100 })} />
          <label className="flex items-center gap-2">
            <input type="checkbox" className="accent-primary" checked={settings.include_surroundings} onChange={(e) => change({ include_surroundings: e.target.checked })} />
            Include shade from nearby buildings
          </label>
        </div>
      </details>
      {!machines && <p className="text-muted-foreground text-sm">No room has heating or cooling. To add it, select a room and set its temperatures under Properties.</p>}
      <Button type="submit" disabled={run.isPending || !weather} className="justify-self-start">
        {run.isPending ? "Starting" : props.dirty ? "Save and calculate" : "Calculate"}
      </Button>
      <ErrorMessage error={run.error} />
    </form>
  )
}

type RoomYear = { room_id: string; name: string; storey: string; hottest_c: number; hottest_at: string; hot_hours_in_use: number }
type Month = { month: number; hvac_electricity_kwh: number; lighting_kwh: number; equipment_kwh: number }

const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 })
const monthName = (n: number) => new Date(Date.UTC(2025, n - 1)).toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" })
const dateName = (date: string) => `${Number(date.slice(3))} ${monthName(Number(date.slice(0, 2)))}`

/** "21 Jun, 14:30 to 15:30" */
export function hourName(file: RoomFile, hour: number) {
  const { date, minute } = startOf(file, hour)
  return `${dateName(date)}, ${clock(minute)} to ${clock((minute + 60) % 1440)}`
}

const show = (room: string) => {
  const place = find(useStudio.getState().scene, room)
  if (place?.storey) useStudio.getState().set({ storeyId: place.storey.id, selected: [room] })
}

export function HeatDetails({ project, job, name }: { project: string; job: Job; name: string }) {
  const { data } = useQuery(queries.output(project, job.id, name))
  const { day, minute } = useSun()
  const scene = useStudio((s) => s.scene)
  const active = useStudio((s) => s.storeyId)
  const picked = useStudio((s) => find(s.scene, s.selected[0])?.room?.id)
  if (!data || !("rooms" in data)) return <p role="status">Loading the result</p>
  const rooms = job.summary.rooms as RoomYear[]
  const chosen = rooms.find((r) => r.room_id === picked) ?? rooms[0]!
  const hour = hourOf(data, day, minute)
  const now = new Map(data.rooms.map((r) => [r.id, r.values[hour]!]))
  return (
    <>
      <table className="w-full">
        <caption className="text-muted-foreground caption-bottom pt-1 text-left">Now: {hourName(data, hour)}. Too hot: hours in the year above {String(job.settings.too_hot_c)} °C while in use.</caption>
        <thead className="text-muted-foreground text-left">
          <tr><th scope="col" className="font-normal">Room</th>{["Now", "Hottest", "Too hot"].map((n) => <th key={n} scope="col" className="pl-2 text-right font-normal">{n}</th>)}</tr>
        </thead>
        <tbody>
          {rooms.map((r) => (
            <tr key={r.room_id} className={r === chosen ? "bg-secondary" : undefined}>
              <th scope="row" className="py-0.5 text-left font-normal">
                <button type="button" className="text-left hover:underline" onClick={() => show(r.room_id)}>{r.name}{find(scene, r.room_id)?.storey?.id !== active && <span className="text-muted-foreground block">{r.storey}</span>}</button>
              </th>
              {[VARIABLES[data.variable]!.read(now.get(r.room_id)!), `${r.hottest_c.toFixed(1)} °C`, `${whole.format(r.hot_hours_in_use)} h`].map((text, i) => <td key={i} className="pl-2 text-right font-medium whitespace-nowrap tabular-nums">{text}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <RoomChart file={data} rooms={rooms} chosen={chosen} />
      <Electricity job={job} />
    </>
  )
}

/** One room through the chosen day, or its highest hour on every day of the year. */
function RoomChart({ file, rooms, chosen }: { file: RoomFile; rooms: RoomYear[]; chosen: RoomYear }) {
  const { day, minute } = useSun()
  const [span, setSpan] = useState<"day" | "year">("day")
  const { title, read } = VARIABLES[file.variable]!
  const values = file.rooms.find((r) => r.id === chosen.room_id)!.values
  const length = values.length
  const midnight = hourOf(file, day, 1439) - 23 // the first hour that begins on this day
  const daily = (all: number[]) => Array.from({ length: Math.floor(length / 24) }, (_, d) => Math.max(...all.slice(d * 24, d * 24 + 24)))
  const hourly = (all: number[]) => Array.from({ length: 24 }, (_, h) => all[(midnight + h + length) % length]!)
  const cut = span === "day" ? hourly : daily
  const lines = [{ name: chosen.name, color: "var(--primary)", values: cut(values) }]
  if (file.unit === "°C") lines.push({ name: "Outdoor air", color: "#84939a", values: cut(file.outdoors) })
  const hour = hourOf(file, day, minute)
  const at = span === "day" ? (hour - midnight + length) % length : Math.floor(hour / 24)
  const point = Math.min(at, lines[0]!.values.length - 1)
  const stops = evenStops(Math.min(...lines.flatMap((l) => l.values)), Math.max(...lines.flatMap((l) => l.values)))
  const x = (i: number) => 26 + (i / (lines[0]!.values.length - 1)) * 226
  const y = (v: number) => 100 - ((v - stops[0]!) / (stops[4]! - stops[0]!)) * 92
  const ticks = span === "day" ? [0, 6, 12, 18, 23].map((h) => [h, clock(startOf(file, midnight + h).minute)] as const) : [0, 3, 6, 9].map((m) => [Math.round(m * 30.4), monthName(m + 1)] as const)
  const go = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const share = Math.min(1, Math.max(0, (((e.clientX - box.left) / box.width) * 256 - 26) / 226))
    const to = startOf(file, span === "day" ? midnight + Math.round(share * 23) : Math.round(share * (lines[0]!.values.length - 1)) * 24 + 12)
    useSun.setState({ playing: false, ...(span === "day" ? { minute: to.minute } : { day: `${day.slice(0, 4)}-${to.date}` }) })
  }
  return (
    <figure className="grid gap-2 border-t pt-3">
      <SelectField label="Room" value={chosen.room_id} onChange={show} options={rooms.map((r) => [r.room_id, r.name] as const)} />
      <div role="group" aria-label="Chart" className="flex gap-1">
        {([["day", "This day"], ["year", "Whole year"]] as const).map(([value, label]) => (
          <Button key={value} variant="outline" size="xs" aria-pressed={span === value} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground" onClick={() => setSpan(value)}>{label}</Button>
        ))}
      </div>
      <figcaption className="grid gap-0.5">
        <span>{title}, {span === "day" ? hourName(file, hour) : `highest hour of each day, ${dateName(startOf(file, at * 24 + 12).date)}`}</span>
        {lines.map((l) => (
          <span key={l.name} className="flex items-center gap-1.5">
            <span aria-hidden className="h-0.5 w-4" style={{ background: l.color }} />
            {l.name}<span className="ml-auto font-medium tabular-nums">{read(l.values[point]!)}</span>
          </span>
        ))}
      </figcaption>
      <svg viewBox="0 0 256 114" className="w-full cursor-crosshair touch-pan-y" role="img" aria-label={`${title} in ${chosen.name}, ${span === "day" ? "hour by hour" : "highest hour of each day"}`}
        onPointerDown={go} onPointerMove={(e) => e.buttons > 0 && go(e)}
      >
        {stops.map((s) => (
          <g key={s}>
            <path d={`M26 ${y(s)}H252`} stroke="var(--border)" />
            <text x="22" y={y(s)} fontSize="8" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{s.toLocaleString("en-GB")}</text>
          </g>
        ))}
        {ticks.map(([i, label], n) => <text key={label} x={x(i)} y="111" fontSize="8" textAnchor={n === 0 ? "start" : span === "day" && n === ticks.length - 1 ? "end" : "middle"} className="fill-muted-foreground">{label}</text>)}
        {[...lines].reverse().map((l) => <polyline key={l.name} points={l.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")} fill="none" stroke={l.color} strokeWidth={span === "day" ? 2 : 1} strokeLinejoin="round" strokeLinecap="round" />)}
        <path d={`M${x(point)} 8V100`} stroke="var(--foreground)" strokeWidth="0.75" />
        {lines.map((l) => <circle key={l.name} cx={x(point)} cy={y(l.values[point]!)} r="3.5" fill={l.color} stroke="var(--card)" strokeWidth="1.5" />)}
      </svg>
      <Button variant="outline" size="xs" className="justify-self-start"
        onClick={() => useSun.setState({ playing: false, day: day.slice(0, 5) + chosen.hottest_at.slice(5, 10), minute: Number(chosen.hottest_at.slice(11, 13)) * 60 + Number(chosen.hottest_at.slice(14, 16)) })}>
        Go to the hottest hour
      </Button>
      {span === "day" && (
        <details>
          <summary className="text-muted-foreground cursor-pointer">As a table</summary>
          <table className="w-full">
            <thead className="text-muted-foreground"><tr><th scope="col" className="text-left font-normal">From</th>{lines.map((l) => <th key={l.name} scope="col" className="text-right font-normal">{l.name}</th>)}</tr></thead>
            <tbody>{lines[0]!.values.map((_, h) => <tr key={h}><th scope="row" className="text-left font-normal tabular-nums">{clock(startOf(file, midnight + h).minute)}</th>{lines.map((l) => <td key={l.name} className="text-right tabular-nums">{read(l.values[h]!)}</td>)}</tr>)}</tbody>
          </table>
        </details>
      )}
    </figure>
  )
}

function Electricity({ job }: { job: Job }) {
  const { electricity_kwh: year, electricity_kwh_m2: each } = job.summary as { electricity_kwh: number; electricity_kwh_m2: number }
  const months = (job.summary.months as Month[]).map((m) => ({ ...m, gains: m.lighting_kwh + m.equipment_kwh, all: m.hvac_electricity_kwh + m.lighting_kwh + m.equipment_kwh }))
  const most = evenStops(0, Math.max(...months.map((m) => m.all)))[4]!
  return (
    <section aria-label="Electricity" className="grid gap-2 border-t pt-3">
      <p>Electricity in the year: <strong className="tabular-nums">{whole.format(year)} kWh</strong><span className="text-muted-foreground block">{each} kWh for each m² of floor, for lights, equipment, heating and cooling</span></p>
      <svg viewBox="0 0 256 80" className="w-full" role="img" aria-label="Electricity in each month, in kWh">
        {[0, 0.5, 1].map((s) => (
          <g key={s}>
            <path d={`M26 ${64 - s * 56}H252`} stroke="var(--border)" />
            <text x="22" y={64 - s * 56} fontSize="8" textAnchor="end" dominantBaseline="central" className="fill-muted-foreground">{(s * most).toLocaleString("en-GB")}</text>
          </g>
        ))}
        {months.map(({ month, all }, i) => {
          const [left, tall] = [28 + i * 18.75, (all / most) * 56]
          const curve = Math.min(2, tall)
          return (
            <g key={month}>
              <title>{`${monthName(month)}: ${whole.format(all)} kWh`}</title>
              <path d={`M${left} 8h16.75V64h-16.75Z`} fill="transparent" />
              <path d={`M${left} 64V${64 - tall + curve}q0-${curve} ${curve}-${curve}h${16.75 - 2 * curve}q${curve} 0 ${curve} ${curve}V64Z`} fill="var(--primary)" />
              <text x={left + 8.4} y="75" fontSize="8" textAnchor="middle" className="fill-muted-foreground">{monthName(month)[0]}</text>
            </g>
          )
        })}
      </svg>
      <details>
        <summary className="text-muted-foreground cursor-pointer">Month by month</summary>
        <table className="w-full">
          <thead className="text-muted-foreground"><tr><th scope="col" className="text-left font-normal">kWh</th>{["Heating and cooling", "Lights and equipment"].map((n) => <th key={n} scope="col" className="pl-2 text-right font-normal">{n}</th>)}</tr></thead>
          <tbody>{months.map((m) => <tr key={m.month}><th scope="row" className="text-left font-normal">{monthName(m.month)}</th><td className="text-right tabular-nums">{whole.format(m.hvac_electricity_kwh)}</td><td className="text-right tabular-nums">{whole.format(m.gains)}</td></tr>)}</tbody>
        </table>
      </details>
    </section>
  )
}
