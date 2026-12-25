import { useMutation } from "@tanstack/react-query"
import { lazy, Suspense, useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { FindPlace } from "@/features/gis/find-place"
import { NumberField } from "@/features/studio/fields"
import type { Polygon } from "@/lib/geojson"
import { call, http, type Schemas } from "@/services/api"
import { boxAround, FIRST_YEAR, monthName, sizeOf, usualYears, type Box, type Point } from "./city"

const CityMap = lazy(() => import("./city-map")) // the map library is large
const PATNA: Box = [85.02, 25.54, 85.28, 25.68]
const [SMALLEST, LARGEST] = [3, 40] // km
const within = (km: number) => Math.min(LARGEST, Math.max(SMALLEST, km))
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1)

export function StudyForm({ project, plot, middle, onStarted, onCancel }: {
  project: string; plot: Polygon | null; middle: Point | null; onStarted: (id: string) => void; onCancel?: () => void
}) { // prettier-ignore
  const [name, setName] = useState(middle ? "Around the plot" : "Patna")
  const [area, setArea] = useState(() => (middle ? { center: middle, width_km: 20, height_km: 20 } : sizeOf(PATNA)))
  const [months, setMonths] = useState<[number, number]>([3, 5])
  const usual = usualYears(new Date(), months)
  const [years, setYears] = useState<[number, number] | null>(null) // null: the usual ones
  const [earlier, setEarlier] = useState<[number, number] | null>(null)
  const [compare, setCompare] = useState(true)
  const [cell_m, setCell] = useState<480 | 960>(480)
  const box = boxAround(area.center, area.width_km, area.height_km)
  const later = years ?? usual.years
  const before = earlier ?? usual.earlier
  const begin = useMutation({
    mutationFn: (body: Schemas["HeatMapIn"]) => call(http.POST("/api/v1/projects/{project_id}/heat-maps", { params: { path: { project_id: project } }, body })),
    onSuccess: (made) => onStarted(made.id),
  })
  return (
    <section aria-labelledby="new-study" className="grid gap-5">
      <h2 id="new-study" className="text-xl">New study</h2>
      <div className="grid items-start gap-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <div className="grid gap-5">
          <FindPlace
            onGo={(center, found) => {
              if (found) setName(found.name.slice(0, 80))
              const size = found?.box ? sizeOf(found.box as Box) : { center, width_km: 20, height_km: 20 }
              setArea({ center: size.center, width_km: within(size.width_km), height_km: within(size.height_km) })
            }}
          />
          <form
            className="grid gap-5"
            onSubmit={(event) => {
              event.preventDefault()
              begin.mutate({ name, box, months, years: later, earlier_years: compare ? before : null, cell_m })
            }}
          >
            <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required />
            <div className="grid gap-2">
              <div className="grid grid-cols-2 gap-3">
                <NumberField label="West to east (km)" value={Math.round(area.width_km * 10) / 10} min={SMALLEST} max={LARGEST} onCommit={(width_km) => setArea({ ...area, width_km })} />
                <NumberField label="South to north (km)" value={Math.round(area.height_km * 10) / 10} min={SMALLEST} max={LARGEST} onCommit={(height_km) => setArea({ ...area, height_km })} />
              </div>
              <p className="text-muted-foreground text-sm">From {SMALLEST} to {LARGEST} km. Click the map to move the area. Include some countryside: every place is compared with the area's typical land.</p>
            </div>
            <fieldset className="grid gap-2">
              <legend className="mb-1.5 font-medium">Months</legend>
              <div className="flex items-center gap-2">
                <Month label="First month" value={months[0]} onChange={(m) => setMonths([m, months[1]])} />
                to
                <Month label="Last month" value={months[1]} onChange={(m) => setMonths([months[0], m])} />
              </div>
              <p className="text-muted-foreground text-sm">Choose hot months with clear skies. Clouds hide the ground, so the monsoon leaves few usable images.</p>
            </fieldset>
            <Years legend="Years" value={later} onChange={setYears} />
            <div className="grid gap-2">
              <label className="flex items-center gap-2">
                <input type="checkbox" className="accent-primary" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
                Compare with earlier years
              </label>
              {compare && <Years legend="Earlier years" value={before} onChange={setEarlier} />}
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="cells">Cells</Label>
              <NativeSelect id="cells" value={cell_m} onChange={(e) => setCell(Number(e.target.value) as 480 | 960)}>
                <NativeSelectOption value={480}>480 m, about a neighbourhood</NativeSelectOption>
                <NativeSelectOption value={960}>960 m, about a ward</NativeSelectOption>
              </NativeSelect>
            </div>
            <ErrorMessage error={begin.error} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={begin.isPending}>Start the study</Button>
              {onCancel && <Button type="button" variant="outline" onClick={onCancel}>Back to studies</Button>}
            </div>
          </form>
        </div>
        <div className="order-first h-72 overflow-hidden rounded-lg border lg:order-none lg:h-[36rem]">
          <Suspense fallback={null}>
            <CityMap box={box} outlined plot={plot} onPick={(center) => setArea({ ...area, center })} />
          </Suspense>
        </div>
      </div>
    </section>
  )
}

function Month({ label, value, onChange }: { label: string; value: number; onChange: (month: number) => void }) {
  return (
    <NativeSelect aria-label={label} value={value} onChange={(e) => onChange(Number(e.target.value))}>
      {MONTHS.map((m) => <NativeSelectOption key={m} value={m}>{monthName(m)}</NativeSelectOption>)}
    </NativeSelect>
  )
}

function Years({ legend, value, onChange }: { legend: string; value: [number, number]; onChange: (years: [number, number]) => void }) {
  const now = new Date().getUTCFullYear()
  return (
    <fieldset className="grid grid-cols-2 gap-3">
      <legend className="mb-1.5 font-medium">{legend}</legend>
      <NumberField label="First" value={value[0]} min={FIRST_YEAR} max={now} onCommit={(y) => onChange([Math.round(y), Math.max(Math.round(y), value[1])])} />
      <NumberField label="Last" value={value[1]} min={FIRST_YEAR} max={now} onCommit={(y) => onChange([Math.min(value[0], Math.round(y)), Math.round(y)])} />
    </fieldset>
  )
}
