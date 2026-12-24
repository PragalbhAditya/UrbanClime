import { useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { toast } from "sonner"
import { ConfirmButton } from "@/components/confirm-button"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { dateTime } from "@/lib/format"
import { call, http, type Schemas } from "@/services/api"
import { useAction } from "@/services/queries"
import { ALL_KINDS, HAS_HEIGHT, HAS_WIDTH, KINDS, type Feature, type Kind } from "./kinds"

type Props = {
  projectId: string
  features: Feature[]
  hidden: ReadonlySet<Kind>
  onToggle: (kind: Kind) => void
  canEdit: boolean
  adding: Kind | null
  onAdd: (kind: Kind | null) => void
  onSelect: (feature: Feature) => void
  onBrought: (radius: number) => void
}

export function SurroundingsPanel({ projectId, features, hidden, onToggle, canEdit, adding, onAdd, onSelect, onBrought }: Props) {
  const [kind, setKind] = useState<Kind>("building")
  const [radius, setRadius] = useState(250)
  const bring = useMutation({
    mutationFn: () =>
      call(
        http.POST("/api/v1/projects/{project_id}/site/features/import", {
          params: { path: { project_id: projectId } },
          body: { radius_m: radius },
        }),
      ),
    onSuccess: ({ added, problems }) => {
      onBrought(radius)
      if (problems.length) toast.warning(problems.join(" "))
      else toast.success(added ? `${added} objects added to the map` : "OpenStreetMap has nothing here yet. Add it by hand.")
    },
  })
  const unknown = features.filter((f) => f.kind === "building" && f.height_m === null)
  const next = unknown[0]
  const buildings = features.filter((f) => f.kind === "building").length

  return (
    <section aria-labelledby="surroundings" className="grid gap-4 border-t pt-5">
      <h2 id="surroundings">Surroundings</h2>
      {features.length > 0 && (
        <ul className="grid gap-1.5">
          {ALL_KINDS.map((k) => ({ k, count: features.filter((f) => f.kind === k).length }))
            .filter(({ count }) => count > 0)
            .map(({ k, count }) => (
              <li key={k}>
                <label className="flex items-center gap-2.5">
                  <input type="checkbox" className="accent-primary size-4" checked={!hidden.has(k)} onChange={() => onToggle(k)} />
                  <span aria-hidden className="size-3 rounded-sm" style={{ background: KINDS[k].color }} />
                  {KINDS[k].label}
                  <span className="text-muted-foreground ml-auto tabular-nums">{count}</span>
                </label>
              </li>
            ))}
        </ul>
      )}
      {unknown.length > 0 && (
        <div className="bg-secondary grid justify-items-start gap-2 rounded-md p-3">
          <p>
            {unknown.length} of {buildings} buildings have no known height. They can't cast shadows until they do.
          </p>
          {canEdit && next && (
            <Button variant="outline" size="sm" onClick={() => onSelect(next)}>
              Add the next height
            </Button>
          )}
        </div>
      )}
      {canEdit && (
        <>
          <div className="grid gap-2">
            <Label htmlFor="radius">Bring in what OpenStreetMap knows</Label>
            <div className="flex flex-wrap gap-2">
              <NativeSelect id="radius" value={radius} onChange={(e) => setRadius(Number(e.target.value))}>
                {[100, 250, 500, 1000].map((m) => (
                  <NativeSelectOption key={m} value={m}>
                    Within {m} m
                  </NativeSelectOption>
                ))}
              </NativeSelect>
              <Button variant="outline" disabled={bring.isPending} onClick={() => bring.mutate()}>
                {bring.isPending ? "Looking" : "Bring in"}
              </Button>
            </div>
            <ErrorMessage error={bring.error} />
            <p className="text-muted-foreground text-sm">
              Only a rounded area is sent, never your plot's outline. Things you added or corrected are kept.
            </p>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="kind">Add something by hand</Label>
            {adding ? (
              <>
                <p>
                  {KINDS[adding].draw === "point"
                    ? "Click where it stands."
                    : KINDS[adding].draw === "polygon"
                      ? "Click each corner, then the first corner again."
                      : "Click along it, then click the last point again."}
                </p>
                <Button variant="outline" className="justify-self-start" onClick={() => onAdd(null)}>
                  Cancel
                </Button>
              </>
            ) : (
              <div className="flex flex-wrap gap-2">
                <NativeSelect id="kind" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
                  {ALL_KINDS.map((k) => (
                    <NativeSelectOption key={k} value={k}>
                      {KINDS[k].one}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
                <Button variant="outline" onClick={() => onAdd(kind)}>
                  Place on map
                </Button>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}

const HEIGHT_SOURCES: Record<Schemas["HeightSource"], string> = {
  user: "Entered by hand",
  tagged: "Recorded in OpenStreetMap",
  estimated_from_levels: "Estimated: number of floors × 3 m",
}

const asNumber = (value: FormDataEntryValue | null) => (value === null || value === "" ? null : Number(value))

export function FeatureDetails(props: { projectId: string; feature: Feature; canEdit: boolean; onClose: () => void }) {
  const { projectId, feature, canEdit, onClose } = props
  const params = { path: { project_id: projectId, feature_id: feature.id } }
  const url = "/api/v1/projects/{project_id}/site/features/{feature_id}" as const
  const save = useMutation({
    mutationFn: (body: Schemas["FeaturePatch"]) => call(http.PATCH(url, { params, body })),
    onSuccess: () => {
      toast.success("Changes saved")
      onClose()
    },
  })
  const remove = useAction(() => call(http.DELETE(url, { params })).then(onClose), "Removed from the map")
  const [height, width, ground] = [HAS_HEIGHT.includes(feature.kind), HAS_WIDTH.includes(feature.kind), feature.kind === "elevation"]

  return (
    <section aria-labelledby="object" className="grid gap-4">
      <h2 id="object">{feature.name || KINDS[feature.kind].one}</h2>
      <form
        className="grid gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          save.mutate({
            name: String(form.get("name")),
            ...(height && { height_m: asNumber(form.get("height")) }),
            ...(width && { width_m: asNumber(form.get("width")) }),
            ...(ground && { elevation_m: asNumber(form.get("ground")) }),
          })
        }}
      >
        <fieldset disabled={!canEdit} className="grid gap-3">
          <Field label="Name" name="name" defaultValue={feature.name} maxLength={160} />
          {height && (
            <Field
              label="Height (m)"
              name="height"
              type="number"
              min={0.1}
              max={1000}
              step="any"
              autoFocus
              defaultValue={feature.height_m ?? ""}
              hint={feature.height_source ? HEIGHT_SOURCES[feature.height_source] : "Unknown. Leave empty if you're not sure."}
            />
          )}
          {width && (
            <Field label="Width (m)" name="width" type="number" min={0.1} max={200} step="any" defaultValue={feature.width_m ?? ""} />
          )}
          {ground && (
            <Field
              label="Height above sea level (m)"
              name="ground"
              type="number"
              min={-500}
              max={9000}
              step="any"
              defaultValue={feature.elevation_m ?? ""}
            />
          )}
        </fieldset>
        <ErrorMessage error={save.error} />
        <div className="flex flex-wrap gap-2">
          {canEdit && (
            <Button type="submit" disabled={save.isPending}>
              Save changes
            </Button>
          )}
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
          {canEdit && (
            <ConfirmButton
              type="button"
              variant="ghost"
              question="Remove this from the map?"
              consequence="It's removed for everyone. Bringing in surroundings again restores it if it came from OpenStreetMap."
              confirm="Remove"
              onConfirm={() => remove.mutate()}
            >
              Remove
            </ConfirmButton>
          )}
        </div>
      </form>
      <dl className="text-muted-foreground grid gap-2 border-t pt-4 text-sm">
        <Fact label="Source">{feature.source}</Fact>
        {feature.licence && <Fact label="Licence">{feature.licence}</Fact>}
        <Fact label="Added">{dateTime(feature.acquired_at)}</Fact>
        {feature.data_date && <Fact label="Data as of">{dateTime(feature.data_date)}</Fact>}
        {feature.resolution_m && <Fact label="Resolution">About {feature.resolution_m} m</Fact>}
        <Fact label="Coordinate system">{feature.crs}</Fact>
      </dl>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2">
      <dt>{label}</dt>
      <dd className="text-foreground break-words">{children}</dd>
    </div>
  )
}
