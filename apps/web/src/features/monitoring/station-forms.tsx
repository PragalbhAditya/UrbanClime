import { useMutation } from "@tanstack/react-query"
import { lazy, Suspense, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import type { Polygon } from "@/lib/geojson"
import { today } from "@/lib/sun"
import { parseCoordinates } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"
import { every, VARIABLES, type Station, type Variable } from "./stations"

const StationMap = lazy(() => import("./station-map"))
const INTERVALS = [60, 300, 600, 900, 1800, 3600]
const place = ([longitude, latitude]: [number, number]) => `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`

/** Adds a station, or changes one when it is given. */
export function StationForm({ project, station, plot, middle, onAdded, children }: {
  project: string; station?: Station; plot: Polygon | null; middle: [number, number] | null
  onAdded?: (made: Schemas["DeviceKeyOut"]) => void; children: ReactNode
}) { // prettier-ignore
  const [open, setOpen] = useState(false)
  const first = station ? place([station.longitude, station.latitude]) : middle ? place(middle) : ""
  const [typed, setPosition] = useState<string | null>(null)
  const position = typed ?? first // the plot may arrive after the form has opened
  const [placement, setPlacement] = useState<Schemas["Placement"]>(station?.placement ?? "outdoors")
  const save = useMutation({
    mutationFn: async (form: FormData) => {
      const at = parseCoordinates(position)
      if (!at) throw new Error("Write the position as latitude, then longitude, such as 25.61750, 85.14350. Or click on the map.")
      const body: Schemas["DeviceIn"] = {
        name: String(form.get("name")), placement, latitude: at[1], longitude: at[0], height_m: Number(form.get("height")),
        hardware: String(form.get("hardware")), shielded: form.has("shielded"), interval_s: Number(form.get("interval")),
      } // prettier-ignore
      if (!station) return onAdded?.(await call(http.POST("/api/v1/projects/{project_id}/devices", { params: { path: { project_id: project } }, body })))
      await call(http.PUT("/api/v1/projects/{project_id}/devices/{device_id}", { params: { path: { project_id: project, device_id: station.id } }, body }))
      toast.success("Changes saved")
    },
    onSuccess: () => setOpen(false),
  })
  const at = parseCoordinates(position)
  const change = (next: boolean) => {
    setOpen(next)
    setPosition(null)
    setPlacement(station?.placement ?? "outdoors")
    save.reset()
  }
  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <form className="grid gap-4" onSubmit={(e) => (e.preventDefault(), save.mutate(new FormData(e.currentTarget)))}>
          <DialogHeader>
            <DialogTitle>{station ? "Edit station" : "Add station"}</DialogTitle>
            <DialogDescription>
              {station ? "If it has moved, retire it and add a new one. Its readings belong to the place where they were taken." : "Where it stands decides what its readings mean, so be exact."}
            </DialogDescription>
          </DialogHeader>
          <ErrorMessage error={save.error} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" name="name" defaultValue={station?.name} maxLength={120} required />
            <div className="grid content-start gap-1.5">
              <Label htmlFor="station-placement">Placed</Label>
              <NativeSelect id="station-placement" className="w-full" value={placement} onChange={(e) => setPlacement(e.target.value as typeof placement)}>
                <NativeSelectOption value="outdoors">Outdoors</NativeSelectOption>
                <NativeSelectOption value="indoors">Indoors</NativeSelectOption>
              </NativeSelect>
            </div>
          </div>
          <Field label="Position" value={position} onChange={(e) => setPosition(e.target.value)} hint="Latitude, then longitude. Or click on the map." required />
          <div className="h-52 overflow-hidden rounded-md border">
            <Suspense fallback={null}>
              <StationMap plot={plot} pins={at ? [{ id: "new", name: "This station", at, look: "bg-primary" }] : []} onPlace={(to) => setPosition(place(to))} />
            </Suspense>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Height (m)" name="height" type="number" min={0} max={300} step="any" defaultValue={station?.height_m ?? 2} hint="Above the ground or floor." required />
            <div className="grid content-start gap-1.5">
              <Label htmlFor="station-interval">Measures</Label>
              <NativeSelect id="station-interval" name="interval" className="w-full" defaultValue={station?.interval_s ?? 300}>
                {[...new Set([...INTERVALS, ...(station ? [station.interval_s] : [])])].map((s) => <NativeSelectOption key={s} value={s}>{every(s)}</NativeSelectOption>)}
              </NativeSelect>
            </div>
          </div>
          <Field label="Sensor and board" name="hardware" defaultValue={station?.hardware} maxLength={200} placeholder="SHT31 on ESP32" />
          {placement === "outdoors" && (
            <label className="flex items-start gap-2">
              <input type="checkbox" name="shielded" defaultChecked={station?.shielded} className="accent-primary mt-1 size-4" />
              It has a radiation shield. Without one, the sun heats the sensor and it reads too warm.
            </label>
          )}
          <DialogFooter>
            <Button type="submit" disabled={save.isPending}>{station ? "Save changes" : "Register station"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The only time a key is shown. */
export function KeyDialog({ made, onDone }: { made: Schemas["DeviceKeyOut"]; onDone: () => void }) {
  const config = { wifi_name: "", wifi_password: "", url: `${window.location.origin}/api/v1/readings`, key: made.key, interval_s: made.interval_s }
  const text = JSON.stringify(config, null, 2)
  return (
    <Dialog open onOpenChange={(open) => !open && onDone()}>
      <DialogContent onInteractOutside={(e) => e.preventDefault()}>
        <DialogHeader>
          <DialogTitle>Connect {made.name}</DialogTitle>
          <DialogDescription>
            Fill in your Wi-Fi and save this as config.json on the station. The key is shown only now. Anyone who has it can send readings as this station.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-1.5">
          <Label htmlFor="station-config">config.json</Label>
          <Textarea id="station-config" readOnly rows={8} value={text} className="font-mono text-sm" onFocus={(e) => e.target.select()} />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => void navigator.clipboard.writeText(text).then(() => toast.success("Copied"), () => toast.error("Select the text and copy it."))}>Copy</Button>
          <Button onClick={onDone}>Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function CalibrationForm({ project, station }: { project: string; station: Station }) {
  const [open, setOpen] = useState(false)
  const measured = [...new Set([...station.latest.map((l) => l.variable), ...(Object.keys(station.offsets) as Variable[])])]
  const save = useMutation({
    mutationFn: (form: FormData) =>
      call(
        http.PUT("/api/v1/projects/{project_id}/devices/{device_id}/calibration", {
          params: { path: { project_id: project, device_id: station.id } },
          body: { offsets: Object.fromEntries(measured.map((v) => [v, Number(form.get(v))])), calibrated_on: String(form.get("on")), note: String(form.get("note")) },
        }),
      ),
    onSuccess: () => {
      setOpen(false)
      toast.success("Correction saved")
    },
  })
  return (
    <Dialog open={open} onOpenChange={(next) => (setOpen(next), save.reset())}>
      <DialogTrigger asChild><Button variant="outline" size="sm" disabled={measured.length === 0}>Calibrate</Button></DialogTrigger>
      <DialogContent>
        <form className="grid gap-4" onSubmit={(e) => (e.preventDefault(), save.mutate(new FormData(e.currentTarget)))}>
          <DialogHeader>
            <DialogTitle>Calibrate {station.name}</DialogTitle>
            <DialogDescription>
              Leave the station beside a reference instrument for a day. Enter what to add to its readings to match. It applies from the next reading on. Earlier ones keep theirs.
            </DialogDescription>
          </DialogHeader>
          <ErrorMessage error={save.error} />
          {measured.map((v) => (
            <Field key={v} label={`${VARIABLES[v].title} (${VARIABLES[v].unit})`} name={v} type="number" step="any" defaultValue={station.offsets[v] ?? 0} required />
          ))}
          <Field label="Date" name="on" type="date" defaultValue={today(station.zone)} max={today(station.zone)} required />
          <Field label="Compared with" name="note" maxLength={300} defaultValue={station.calibration_note} hint="The instrument, its own certificate and where you compared them." required />
          <DialogFooter><Button type="submit" disabled={save.isPending}>Save correction</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
