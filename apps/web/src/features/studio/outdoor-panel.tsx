import { useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { clock } from "@/lib/sun"
import type { Schemas } from "@/services/api"
import { SelectField } from "./fields"
import { LineChart, LineKey } from "./line-chart"
import { heatStress, hourIn, minuteOf, spanName, VARIABLES } from "./results"
import { useRun, type RunProps } from "./run"
import type { Job } from "./simulations"
import { useSun } from "./store"
import { WeatherPicker } from "./weather-picker"

type Ground = NonNullable<Schemas["OutdoorSettings"]["other_ground"]>

export function OutdoorForm(props: RunProps) {
  const day = useSun((s) => s.day)
  const weather = useSun((s) => s.weather)
  const [when, setWhen] = useState<"hottest" | "date">("hottest")
  const [cell, setCell] = useState("1")
  const [margin, setMargin] = useState("0")
  const [ground, setGround] = useState<Ground>("soil")
  const [around, setAround] = useState(true)
  const run = useRun(props)
  const start = () =>
    run.mutate({
      engine: "outdoor",
      weather_id: weather,
      date: when === "date" ? day : null,
      cell_m: Number(cell),
      ground_margin_m: Number(margin),
      other_ground: ground,
      include_surroundings: around,
    })
  return (
    <form className="grid gap-3 border-t pt-4" onSubmit={(e) => (e.preventDefault(), start())}>
      <div>
        <h2>Heat outdoors</h2>
        <p className="text-muted-foreground text-sm">Shows how hot it feels to stand on the plot through one day, with its sun, shade, walls, trees and ground.</p>
      </div>
      <WeatherPicker project={props.project} value={weather} onChange={(weather) => useSun.setState({ weather })} />
      <SelectField label="Day" value={when} onChange={setWhen} options={[["hottest", "The hottest day in this weather"], ["date", "The date above"]]} />
      <div className="grid grid-cols-2 gap-3">
        <SelectField label="Detail" value={cell} onChange={setCell} options={[["0.5", "0.5 m cells"], ["1", "1 m cells"], ["2", "2 m cells"], ["5", "5 m cells"]]} />
        <SelectField label="Ground" value={margin} onChange={setMargin} options={[["0", "The plot"], ["10", "10 m beyond it"], ["25", "25 m beyond it"]]} />
      </div>
      <SelectField label="Where no surface is drawn" value={ground} onChange={setGround} options={[["soil", "Bare soil"], ["grass", "Grass"], ["paving", "Paving"], ["asphalt", "Asphalt"]]} />
      <label className="flex items-center gap-2">
        <input type="checkbox" className="accent-primary" checked={around} onChange={(e) => setAround(e.target.checked)} />
        Include nearby buildings, roads and greenery
      </label>
      <Button type="submit" disabled={run.isPending || !weather} className="justify-self-start">{run.isPending ? "Starting" : props.dirty ? "Save and calculate" : "Calculate"}</Button>
      <ErrorMessage error={run.error} />
    </form>
  )
}

type Hour = {
  starts_at: string; air_c: number; humidity_percent: number; wind_m_s: number; shaded_percent: number | null
  utci_mean_c: number | null; utci_lowest_c: number | null; utci_highest_c: number | null; mean_radiant_temperature_mean_c: number
} // prettier-ignore

const COVER = [["built", "Buildings and walls"], ["paved", "Paving and roads"], ["grass", "Grass"], ["soil", "Bare soil"], ["water", "Water"]] as const
const degrees = (value: number | null) => (value === null ? "Not defined" : `${value.toFixed(1)} °C`)

export function OutdoorDetails({ job, variable }: { job: Job; variable: string }) {
  const { minute, fitHour } = useSun()
  const { hours, hottest, cover, strong_heat_stress_mean_h: stressed } = job.summary as unknown as {
    hours: Hour[]; hottest: Hour; cover: Record<string, number>; strong_heat_stress_mean_h: number
  } // prettier-ignore
  const starts = hours.map((h) => h.starts_at)
  const at = hourIn(starts, minute)
  const now = hours[at]!
  const go = (hour: Hour) => useSun.setState({ playing: false, minute: minuteOf(hour.starts_at) + 30 })
  const lines = [
    ...(hours.every((h) => h.utci_mean_c !== null) ? [{ name: "Feels like (UTCI)", color: "var(--primary)", values: hours.map((h) => h.utci_mean_c!) }] : []),
    { name: "Air", color: "#84939a", values: hours.map((h) => h.air_c) },
  ]
  return (
    <>
      {VARIABLES[variable]!.spread && variable !== "strong_heat_stress" && (
        <label className="flex items-center gap-2">
          <input type="checkbox" className="accent-primary" checked={fitHour} onChange={(e) => useSun.setState({ fitHour: e.target.checked })} />
          Fit the colours to this hour
        </label>
      )}
      <table className="w-full">
        <caption className="text-muted-foreground pb-1 text-left">Average on open ground, {spanName(now.starts_at)}</caption>
        <tbody>
          {[
            ["Feels like (UTCI)", degrees(now.utci_mean_c)],
            ["From the coolest to the hottest spot", now.utci_lowest_c === null ? "Not defined" : `${now.utci_lowest_c.toFixed(1)} to ${degrees(now.utci_highest_c)}`],
            ["Mean radiant temperature", degrees(now.mean_radiant_temperature_mean_c)],
            ["Ground in shade", now.shaded_percent === null ? "The sun is down" : `${Math.round(now.shaded_percent)}%`],
          ].map(([name, value]) => (
            <tr key={name}><th scope="row" className="py-0.5 text-left font-normal">{name}</th><td className="pl-2 text-right font-medium whitespace-nowrap tabular-nums">{value}</td></tr>
          ))}
        </tbody>
      </table>
      <p>
        {now.utci_mean_c !== null && <><strong>{heatStress(now.utci_mean_c)}</strong> on average. </>}
        The weather file gives {degrees(now.air_c)} in the air, {now.humidity_percent}% humidity and {now.wind_m_s} m/s of wind.
      </p>
      <figure className="grid gap-2 border-t pt-3">
        <figcaption className="grid gap-0.5">
          <span>Average through the day, {spanName(now.starts_at)}</span>
          <LineKey lines={lines} at={at} read={degrees} />
        </figcaption>
        <LineChart label="Average UTCI and air temperature, hour by hour" lines={lines} at={at} onSeek={(i) => go(hours[i]!)} ticks={[0, 6, 12, 18, 23].map((i) => [i, clock(minuteOf(starts[i]!))] as const)} />
        <Button variant="outline" size="xs" className="justify-self-start" onClick={() => go(hottest)}>Go to the hottest hour</Button>
        <details>
          <summary className="text-muted-foreground cursor-pointer">As a table</summary>
          <table className="w-full">
            <thead className="text-muted-foreground"><tr><th scope="col" className="text-left font-normal">From</th>{["UTCI", "Air", "Shade"].map((n) => <th key={n} scope="col" className="text-right font-normal">{n}</th>)}</tr></thead>
            <tbody>
              {hours.map((h) => (
                <tr key={h.starts_at}>
                  <th scope="row" className="text-left font-normal tabular-nums">{clock(minuteOf(h.starts_at))}</th>
                  {[degrees(h.utci_mean_c), degrees(h.air_c), h.shaded_percent === null ? "Night" : `${Math.round(h.shaded_percent)}%`].map((text, i) => <td key={i} className="text-right tabular-nums">{text}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </figure>
      <p>{VARIABLES.strong_heat_stress!.read(stressed)} on average, day and night.</p>
      <table className="w-full border-t">
        <caption className="text-muted-foreground pb-1 text-left">What covers the plot</caption>
        <tbody>
          {[...COVER.filter(([kind]) => cover[kind]! > 0), ...(cover.under_crowns_or_canopies ? [["under_crowns_or_canopies", "Under trees or canopies"] as const] : [])].map(([kind, name]) => (
            <tr key={kind}><th scope="row" className="py-0.5 text-left font-normal">{name}</th><td className="text-right font-medium tabular-nums">{Math.round(cover[kind]!)}%</td></tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

/** For customers who have ENVI-met, which also models wind and the cooling by plants and water. */
export function EnviMetLink({ project, job }: { project: string; job: Job }) {
  if (!job.outputs.some((o) => o.name === "site.INX")) return null
  return (
    <details>
      <summary className="cursor-pointer">Wind and cooling by plants</summary>
      <div className="text-muted-foreground grid gap-1.5 pt-1.5">
        <p>These need ENVI-met, a separate program with its own licence. Open this file in ENVI-met Spaces, add the trees it lists, and simulate there. We haven't been able to test the file in ENVI-met.</p>
        <a className="text-primary justify-self-start hover:underline" href={`/api/v1/projects/${project}/simulations/${job.id}/outputs/site.INX`} download>Download the site for ENVI-met</a>
      </div>
    </details>
  )
}
