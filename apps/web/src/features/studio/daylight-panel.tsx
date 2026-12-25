import { useMemo, useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { clock } from "@/lib/sun"
import { find } from "./model"
import { NumberField, SelectField } from "./fields"
import { frameName } from "./results"
import { useRun, type RunProps } from "./run"
import type { Job } from "./simulations"
import { useStudio, useSun } from "./store"
import { WeatherPicker } from "./weather-picker"

const MOST_ROOMS = 40
const SURFACES = [["ceiling", "Ceilings"], ["wall", "Walls"], ["floor", "Floors"], ["ground", "Ground outside"], ["outside", "Buildings outside"]] as const // prettier-ignore

/** Where to calculate: one storey or one room. Follows what is selected until someone chooses. */
function usePlaces() {
  const { scene, selected, storeyId } = useStudio()
  const [chosen, setChosen] = useState<string | null>(null)
  const places = useMemo(
    () =>
      scene.buildings.flatMap((b) =>
        b.storeys.filter((s) => s.rooms.length > 0).flatMap((s) => {
          const at = scene.buildings.length > 1 ? `${b.name}, ${s.name}` : s.name
          return [
            { id: s.id, name: s.rooms.length === 1 ? at : `${at}, all ${s.rooms.length} rooms`, rooms: s.rooms.map((r) => r.id) },
            ...(s.rooms.length > 1 ? s.rooms.map((r) => ({ id: r.id, name: `${r.name}, ${at}`, rooms: [r.id] })) : []),
          ]
        }),
      ),
    [scene],
  )
  const room = find(scene, selected[0])?.room?.id
  const place = [chosen, room, storeyId].map((id) => places.find((p) => p.id === id)).find(Boolean) ?? places[0]
  return { places, place, setChosen }
}

export function DaylightForm(props: RunProps) {
  const { day, minute } = useSun()
  const { places, place, setChosen } = usePlaces()
  const [mode, setMode] = useState<"moment" | "year">("moment")
  const [sky, setSky] = useState<"clear" | "overcast">("clear")
  const weather = useSun((s) => s.weather)
  const [hours, setHours] = useState({ from: 8, to: 18 })
  const [cell, setCell] = useState("0.5")
  const [quality, setQuality] = useState<"quick" | "standard" | "fine">("standard")
  const [options, setOptions] = useState({ glare: false, without_shading: false })
  const [reflectance, setReflectance] = useState({ ceiling: 0.7, wall: 0.5, floor: 0.2, ground: 0.2, outside: 0.3 })
  const run = useRun(props)
  if (!place) return <p className="border-t pt-4">Draw a room with a window first. Daylight is calculated inside rooms.</p>
  const tooMany = place.rooms.length > MOST_ROOMS
  const start = () =>
    run.mutate({
      engine: "daylight", mode, room_ids: place.rooms, cell_m: Number(cell), plane_m: 0.8, quality, reflectance, include_surroundings: true,
      sky, occupied_from: hours.from, occupied_to: hours.to, glare: mode === "moment" && options.glare, without_shading: mode === "moment" && options.without_shading,
      ...(mode === "moment" ? { date: day, time: clock(minute) } : { weather_id: weather }),
    }) // prettier-ignore
  return (
    <form className="grid gap-3 border-t pt-4" onSubmit={(e) => (e.preventDefault(), start())}>
      <div>
        <h2>Daylight in rooms</h2>
        <p className="text-muted-foreground text-sm">Light at desk height, 0.8 m above the floor, with reflections between walls, floor and ceiling.</p>
      </div>
      <SelectField label="Where" value={place.id} onChange={setChosen} options={places.map((p) => [p.id, p.name] as const)} hint={tooMany ? `Up to ${MOST_ROOMS} rooms at a time. Choose one room.` : undefined} />
      <SelectField label="When" value={mode} onChange={setMode} options={[["moment", "One moment"], ["year", "Working hours of a year"]]} />
      {mode === "moment" ? (
        <>
          <div className="grid gap-1">
            <Label htmlFor="daylight-time" className="text-muted-foreground text-[0.8125rem] font-normal">Time on {frameName(day)}</Label>
            <Input id="daylight-time" type="time" className="h-8" value={clock(minute)} onKeyDown={(e) => e.stopPropagation()}
              onChange={(e) => e.target.value && useSun.setState({ minute: Number(e.target.value.slice(0, 2)) * 60 + Number(e.target.value.slice(3, 5)), playing: false })} />
          </div>
          <SelectField label="Sky" value={sky} onChange={setSky} options={[["clear", "Clear, with sun"], ["overcast", "Overcast, for the daylight factor"]]} />
          <label className="flex items-center gap-2">
            <input type="checkbox" className="accent-primary" checked={options.glare} onChange={(e) => setOptions({ ...options, glare: e.target.checked })} />
            Check for glare from the window
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" className="accent-primary" checked={options.without_shading} onChange={(e) => setOptions({ ...options, without_shading: e.target.checked })} />
            Compare without overhangs and fins
          </label>
        </>
      ) : (
        <>
          <WeatherPicker project={props.project} value={weather} onChange={(weather) => useSun.setState({ weather })} />
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="From, hour" value={hours.from} min={0} max={23} onCommit={(from) => setHours({ from: Math.round(from), to: Math.max(hours.to, Math.round(from) + 1) })} />
            <NumberField label="To, hour" value={hours.to} min={hours.from + 1} max={24} onCommit={(to) => setHours({ ...hours, to: Math.round(to) })} />
          </div>
        </>
      )}
      <div className="grid grid-cols-2 gap-3">
        <SelectField label="Detail" value={cell} onChange={setCell} options={[["0.25", "0.25 m cells"], ["0.5", "0.5 m cells"], ["1", "1 m cells"]]} />
        <SelectField label="Quality" value={quality} onChange={setQuality} options={[["quick", "Quick"], ["standard", "Standard"], ["fine", "Fine, slower"]]} />
      </div>
      <details>
        <summary className="cursor-pointer text-sm">Light reflected by surfaces</summary>
        <div className="grid grid-cols-2 gap-3 pt-2">
          {SURFACES.map(([key, label]) => (
            <NumberField key={key} label={label} unit="%" value={Math.round(reflectance[key] * 100)} min={0} max={95} onCommit={(v) => setReflectance({ ...reflectance, [key]: v / 100 })} />
          ))}
        </div>
        <p className="text-muted-foreground pt-2 text-sm">Common design values, not taken from your materials. Paint makes the biggest difference.</p>
      </details>
      <Button type="submit" disabled={run.isPending || tooMany || (mode === "year" && !weather)} className="justify-self-start">
        {run.isPending ? "Starting" : props.dirty ? "Save and calculate" : "Calculate"}
      </Button>
      <ErrorMessage error={run.error} />
    </form>
  )
}

type RoomResult = {
  room_id: string; name: string; storey: string; area_m2: number; mean_lux: number; reach_m: number | null
  enough_percent?: number; daylight_factor_mean?: number; glare_probability?: number | null
  sda_percent?: number; ase_percent?: number; useful_mean?: number
} // prettier-ignore

const lux = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 })
/** The bands of Wienold and Christoffersen's daylight glare probability. */
const glare = (p: number) => (p < 0.35 ? "Hard to notice" : p < 0.4 ? "Noticeable" : p < 0.45 ? "Disturbing" : "Intolerable")

export function DaylightDetails({ job, frame }: { job: Job; frame: number }) {
  const frames = (job.summary.frames ?? []) as { label: string; outdoor_lux?: number; rooms: RoomResult[] }[]
  const now = frames[frame]
  const active = useStudio((s) => s.storeyId)
  if (!now) return null
  const yearly = job.settings.mode === "year"
  const overcast = job.settings.sky === "overcast" && !yearly
  const columns: [string, (r: RoomResult) => string][] = yearly
    ? [["Enough light", (r) => `${lux.format(r.sda_percent!)}%`], ["Strong sun", (r) => `${lux.format(r.ase_percent!)}%`]]
    : [["Average", (r) => `${lux.format(r.mean_lux)} lx`], overcast ? ["Daylight factor", (r) => `${r.daylight_factor_mean!.toFixed(1)}%`] : ["300 lx or more", (r) => `${lux.format(r.enough_percent!)}%`]]
  const show = (room: string) => {
    const place = find(useStudio.getState().scene, room)
    if (place?.storey) useStudio.getState().set({ storeyId: place.storey.id, selected: [room] })
  }
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="text-muted-foreground text-left">
            <tr><th scope="col" className="font-normal">Room</th>{columns.map(([name]) => <th key={name} scope="col" className="pl-2 text-right font-normal">{name}</th>)}</tr>
          </thead>
          <tbody>
            {now.rooms.map((r) => (
              <tr key={r.room_id}>
                <th scope="row" className="py-0.5 text-left font-normal">
                  <button type="button" className="text-left hover:underline" onClick={() => show(r.room_id)}>{r.name}{find(useStudio.getState().scene, r.room_id)?.storey?.id !== active && <span className="text-muted-foreground block">{r.storey}</span>}</button>
                </th>
                {columns.map(([name, value]) => <td key={name} className="pl-2 text-right font-medium tabular-nums">{value(r)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {yearly ? (
        <p className="text-muted-foreground">Enough light: the share of floor with 300 lux or more for at least half the working hours (sDA 300/50%). Strong sun: the share with more than 250 hours above 1,000 lux straight from the sun (ASE); above 10% usually means glare.</p>
      ) : (
        <p className="text-muted-foreground">Outside, on open ground: {lux.format(now.outdoor_lux!)} lux.{overcast && " The daylight factor is the share of it that reaches the desk."}</p>
      )}
      {now.rooms.some((r) => r.glare_probability != null) && (
        <ul className="grid gap-1" aria-label="Glare facing the largest window">
          {now.rooms.filter((r) => r.glare_probability != null).map((r) => (
            <li key={r.room_id}>Glare in {r.name}: <span className="font-medium">{glare(r.glare_probability!)}</span> <span className="tabular-nums">(DGP {r.glare_probability!.toFixed(2)})</span></li>
          ))}
        </ul>
      )}
      {now.rooms.some((r) => r.reach_m !== null) && (
        <p>{now.rooms.filter((r) => r.reach_m !== null).map((r) => `${r.name}: enough light up to ${r.reach_m!.toFixed(1)} m from the window wall`).join(". ")}.</p>
      )}
    </>
  )
}
