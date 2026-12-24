import { useMutation } from "@tanstack/react-query"
import { useRef, useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { dateTime } from "@/lib/format"
import { polygonsIn, type Candidate, type Polygon } from "@/lib/geojson"
import { area, compass, coordinates, length, type AreaUnit } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"

export type Draft = { boundary: Polygon; origin: Schemas["PlotOrigin"] }

type Props = {
  site: Schemas["SiteOut"] | null
  draft: Draft | null
  measurements: Schemas["Measurements"] | undefined
  problem: Error | null
  unit: AreaUnit
  canEdit: boolean
  drawing: boolean
  center: [number, number]
  onDraw: () => void
  onEdit: () => void
  onCancel: () => void
  onDraft: (draft: Draft) => void
  onSave: () => void
  saving: boolean
}

export function PlotPanel(props: Props) {
  const { site, draft, measurements, unit, canEdit, drawing } = props
  const [form, setForm] = useState(false)
  const [choices, setChoices] = useState<Candidate[]>([])
  const [fileError, setFileError] = useState<Error | null>(null)
  const picker = useRef<HTMLInputElement>(null)

  const choose = (polygon: Polygon) => {
    setChoices([])
    props.onDraft({ boundary: polygon, origin: "geojson" })
  }
  const read = async (file: File) => {
    setFileError(null)
    setChoices([])
    try {
      if (file.size > 10 * 1024 * 1024) throw new Error("This file is over 10 MB. Export only the plot and try again.")
      const found = polygonsIn(await file.text())
      const [only, ...more] = found
      if (only && more.length === 0) choose(only.polygon)
      else setChoices(found.slice(0, 50))
    } catch (error) {
      setFileError(error as Error)
    }
  }

  if (drawing) {
    return (
      <Section>
        <p>Click each corner of the plot. To finish, click the first corner again or press Enter.</p>
        <Button variant="outline" onClick={props.onCancel}>
          Cancel drawing
        </Button>
      </Section>
    )
  }

  return (
    <Section>
      {!site && !draft && (
        <p className="text-muted-foreground">
          {canEdit
            ? "Draw the outline on the map, import it as GeoJSON, or enter its dimensions."
            : "Nobody has added this project's plot yet."}
        </p>
      )}
      <ErrorMessage error={fileError ?? props.problem} />
      {(site || draft) && measurements && <Sizes measurements={measurements} unit={unit} />}
      {site && !draft && (
        <p className="text-muted-foreground text-sm">
          Version {site.revision}, saved {dateTime(site.created_at)}
          {site.saved_by && ` by ${site.saved_by}`}
        </p>
      )}

      {draft && (
        <div className="grid gap-2">
          {draft.boundary.coordinates.length === 1 ? (
            <p className="text-muted-foreground text-sm">
              Drag a corner to move it, or a small dot to add one. Right-click a corner to remove it.
            </p>
          ) : (
            <p className="text-muted-foreground text-sm">This plot has a gap inside, so its corners can't be dragged.</p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button onClick={props.onSave} disabled={props.saving || !measurements || props.problem !== null}>
              Save plot
            </Button>
            <Button variant="outline" onClick={props.onCancel}>
              Discard changes
            </Button>
          </div>
        </div>
      )}

      {canEdit && !draft && (
        <div className="flex flex-wrap gap-2">
          {(site?.boundary as Polygon | undefined)?.coordinates.length === 1 && (
            <Button variant="outline" onClick={props.onEdit}>
              Edit corners
            </Button>
          )}
          <Button variant={site ? "outline" : "default"} onClick={props.onDraw}>
            {site ? "Draw again" : "Draw plot"}
          </Button>
          <input
            ref={picker}
            type="file"
            hidden
            accept=".geojson,.json"
            data-testid="plot-file"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ""
              if (file) void read(file)
            }}
          />
          <Button variant="outline" onClick={() => picker.current?.click()}>
            Import GeoJSON
          </Button>
          <Button variant="outline" aria-expanded={form} onClick={() => setForm(!form)}>
            Enter dimensions
          </Button>
        </div>
      )}

      {choices.length > 0 && (
        <fieldset className="grid gap-2">
          <legend className="mb-2 font-medium">This file has {choices.length} shapes. Which one is the plot?</legend>
          {choices.map((choice, index) => (
            <Button key={index} variant="outline" className="justify-start" onClick={() => choose(choice.polygon)}>
              {choice.name}
            </Button>
          ))}
        </fieldset>
      )}

      {form && canEdit && !draft && (
        <Dimensions
          center={props.center}
          onMade={(boundary) => {
            setForm(false)
            props.onDraft({ boundary, origin: "dimensions" })
          }}
        />
      )}
    </Section>
  )
}

function Section({ children }: { children: React.ReactNode }) {
  return (
    <section aria-labelledby="plot" className="grid justify-items-start gap-3">
      <h2 id="plot">Plot</h2>
      {children}
    </section>
  )
}

function Sizes({ measurements, unit }: { measurements: Schemas["Measurements"]; unit: AreaUnit }) {
  return (
    <div className="grid w-full gap-3" aria-live="polite">
      <dl className="grid grid-cols-2 gap-3">
        <div>
          <dt className="text-muted-foreground">Area</dt>
          <dd className="text-xl font-semibold">{area(measurements.area_m2, unit)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Perimeter</dt>
          <dd className="text-xl font-semibold">{length(measurements.perimeter_m, unit)}</dd>
        </div>
      </dl>
      <details>
        <summary className="cursor-pointer font-medium">{measurements.sides.length} sides</summary>
        <ol className="mt-2 max-h-48 overflow-y-auto">
          {measurements.sides.map((side, index) => (
            <li key={index} className="flex justify-between gap-3 border-t py-1.5 tabular-nums">
              <span>{length(side.length_m, unit)}</span>
              <span className="text-muted-foreground">heading {compass(side.bearing_deg)}</span>
            </li>
          ))}
        </ol>
      </details>
    </div>
  )
}

function Dimensions({ center, onMade }: { center: [number, number]; onMade: (boundary: Polygon) => void }) {
  const make = useMutation({
    mutationFn: (body: Schemas["RectangleIn"]) => call(http.POST("/api/v1/geo/rectangle", { body })),
    onSuccess: (made) => onMade(made.boundary as Polygon),
  })
  return (
    <form
      className="grid w-full gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        const [longitude, latitude] = center
        make.mutate({
          longitude,
          latitude,
          width_m: Number(form.get("width")),
          depth_m: Number(form.get("depth")),
          bearing_deg: Number(form.get("bearing")) % 360,
        })
      }}
    >
      <ErrorMessage error={make.error} />
      <div className="grid grid-cols-2 gap-3">
        <Field label="Width (m)" name="width" type="number" min={1} max={10000} step="any" required />
        <Field label="Depth (m)" name="depth" type="number" min={1} max={10000} step="any" required />
      </div>
      <Field
        label="Direction the depth runs (degrees)"
        name="bearing"
        type="number"
        min={0}
        max={360}
        step="any"
        defaultValue={0}
        required
        hint="0 is north, 90 is east."
      />
      <p className="text-muted-foreground text-sm">Placed at the middle of the map: {coordinates(center)}</p>
      <Button type="submit" className="justify-self-start" disabled={make.isPending}>
        Place plot
      </Button>
    </form>
  )
}
