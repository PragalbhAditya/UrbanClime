import { useMutation, useQuery } from "@tanstack/react-query"
import { lazy, Suspense, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { STATES, VARIABLES, type Station, type Variable } from "@/features/monitoring/stations"
import { SelectField } from "@/features/studio/fields"
import { dateTime } from "@/lib/format"
import type { Polygon } from "@/lib/geojson"
import { parseCoordinates } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { KINDS, MEASURES, type DayShift, type Intervention } from "./interventions"

const StationMap = lazy(() => import("@/features/monitoring/station-map"))
type Role = "" | "treated" | "control"
type Source = "" | "entered" | "simulations"
const ROLES = [["", "Not part of this"], ["treated", "At the intervention"], ["control", "Control, nothing changed there"]] as const
const place = ([longitude, latitude]: [number, number]) => `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`
const pairs = <T extends string>(names: Record<T, string>) => Object.entries(names) as [T, string][]

/** Adds an intervention, or changes one when it is given. */
export function InterventionForm({ intervention, children, ...rest }: Props) {
  const [open, setOpen] = useState(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{intervention ? "Edit intervention" : "Add intervention"}</DialogTitle>
          <DialogDescription>Something really built or planted. Choose the stations and what to look at before you see any result, or chance may choose for you.</DialogDescription>
        </DialogHeader>
        <Fields intervention={intervention} {...rest} onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  )
}

type Given = { project: string; intervention?: Intervention; stations: Station[]; plot: Polygon | null; middle: [number, number] | null; onSaved?: (id: string) => void }
type Props = Given & { children: ReactNode }

function Fields({ project, intervention: old, stations, plot, middle, onSaved, onDone }: Given & { onDone: () => void }) {
  const first = stations[0]!
  const [position, setPosition] = useState(place(old ? [old.longitude, old.latitude] : (middle ?? [first.longitude, first.latitude])))
  const [kind, setKind] = useState<Intervention["kind"]>(old?.kind ?? "tree_planting")
  const [variable, setVariable] = useState<Variable>(old?.variable ?? "air_temperature")
  const [measure, setMeasure] = useState<DayShift["measure"]>(old?.measure ?? "mean")
  const [roles, setRoles] = useState<Record<string, Role>>(() =>
    Object.fromEntries(stations.map((s) => [s.id, old?.treated.includes(s.id) ? "treated" : old?.control.includes(s.id) ? "control" : ""])),
  )
  const [source, setSource] = useState<Source>(old ? (old.prediction?.source ?? "") : "entered")
  const simulated = old?.prediction?.source === "simulations" ? old.prediction : null
  const entered = old?.prediction?.source === "entered" ? old.prediction : null
  const [runs, setRuns] = useState({ before: simulated?.before_job_id ?? "", after: simulated?.after_job_id ?? "", room: simulated?.room_id ?? "" })
  const with_ = (role: Role) => stations.filter((s) => roles[s.id] === role).map((s) => s.id)
  const { unit } = VARIABLES[variable]
  const at = parseCoordinates(position)

  const save = useMutation({
    mutationFn: async (form: FormData) => {
      if (!at) throw new Error("Write the position as latitude, then longitude, such as 25.61750, 85.14350. Or click on the map.")
      if (with_("treated").length === 0) throw new Error("Choose at least one station at the intervention.")
      const text = (name: string) => String(form.get(name) ?? "").trim()
      const number = (name: string) => (text(name) === "" ? null : Number(text(name)))
      const change = number("change")
      const prediction: Schemas["InterventionIn"]["prediction"] =
        source === "simulations" ? { source, before_job_id: runs.before, after_job_id: runs.after, room_id: runs.room }
          : source === "entered" && change !== null ? { source, change, basis: text("basis") } : null // prettier-ignore
      const body: Schemas["InterventionIn"] = {
        name: text("name"), kind, latitude: at[1], longitude: at[0], note: text("note"),
        before_from: text("before_from"), works_from: text("works_from"), works_to: text("works_to"), after_to: text("after_to") || null,
        variable, measure, treated: with_("treated"), control: with_("control"), prediction,
        cost: number("cost"), yearly_saving: number("saving"), yearly_upkeep: number("upkeep"),
      } // prettier-ignore
      return old
        ? call(http.PUT("/api/v1/projects/{project_id}/interventions/{intervention_id}", { params: { path: { project_id: project, intervention_id: old.id } }, body }))
        : call(http.POST("/api/v1/projects/{project_id}/interventions", { params: { path: { project_id: project } }, body }))
    },
    onSuccess: (saved) => {
      toast.success(old ? "Changes saved" : "Intervention saved")
      onSaved?.(saved.id)
      onDone()
    },
  })
  const [change, setChange] = useState(entered ? String(entered.change) : "")
  return (
    <form className="[&_label]:text-foreground grid gap-5 [&_label]:text-sm [&_label]:leading-none [&_label]:font-medium" onSubmit={(e) => (e.preventDefault(), save.mutate(new FormData(e.currentTarget)))}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" name="name" defaultValue={old?.name} maxLength={120} required />
        <SelectField label="What was done" value={kind} options={pairs(KINDS)} onChange={setKind} />
      </div>
      <Field label="Position" value={position} onChange={(e) => setPosition(e.target.value)} hint="Latitude, then longitude. Or click on the map." required />
      <div className="h-52 overflow-hidden rounded-md border">
        <Suspense fallback={null}>
          <StationMap plot={plot} onPlace={(to) => setPosition(place(to))} selected="new"
            pins={[...stations.map((s) => ({ id: s.id, name: s.name, at: [s.longitude, s.latitude] as [number, number], look: "bg-input" })), ...(at ? [{ id: "new", name: "This intervention", at, look: "bg-primary" }] : [])]} />
        </Suspense>
      </div>
      <fieldset className="grid gap-3">
        <legend className="mb-1.5 font-medium">Dates</legend>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Measuring began" name="before_from" type="date" defaultValue={old?.before_from} required />
          <Field label="Works began" name="works_from" type="date" defaultValue={old?.works_from} required />
          <Field label="Works ended" name="works_to" type="date" defaultValue={old?.works_to} required />
          <Field label="Measuring ends" name="after_to" type="date" defaultValue={old?.after_to ?? undefined} hint="Leave empty to go on measuring." />
        </div>
        <p className="text-muted-foreground text-sm">The days of the works count for neither side. At least 14 days before and after are needed, and a month or more is better.</p>
      </fieldset>
      <fieldset className="grid gap-3">
        <legend className="mb-1.5 font-medium">Stations</legend>
        {stations.map((s) => (
          <SelectField key={s.id} label={s.name} value={roles[s.id] ?? ""} options={ROLES} onChange={(role) => setRoles({ ...roles, [s.id]: role })}
            hint={`${s.placement === "indoors" ? "Indoors" : "Outdoors"}${s.state === "online" ? "" : `, ${STATES[s.state].label.toLowerCase()}`}`} />
        ))}
        <p className="text-muted-foreground text-sm">A control is a similar place close by with the same weather, where nothing was changed. Without one, no effect can be shown.</p>
      </fieldset>
      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="mb-1.5 font-medium">What to compare</legend>
        <SelectField label="Reading" value={variable} options={(Object.keys(VARIABLES) as Variable[]).map((v) => [v, VARIABLES[v].title] as const)} onChange={setVariable} />
        <SelectField label="Of each day" value={measure} options={pairs(MEASURES)} onChange={setMeasure} />
      </fieldset>
      <details open={!!old && [old.prediction, old.cost, old.yearly_saving, old.yearly_upkeep].some((v) => v !== null && v !== undefined)} className="grid gap-4">
        <summary className="cursor-pointer font-medium">Prediction and money</summary>
        <div className="grid gap-4 pt-3">
          <SelectField label="Prediction" value={source} onChange={setSource} options={[["", "None"], ["entered", "A number from a study or a supplier"], ["simulations", "Two simulations of a room"]]}
            hint="It is shown beside what is measured and never counts as a measurement." />
          {source === "entered" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={`Predicted change (${unit})`} name="change" type="number" step="any" value={change} onChange={(e) => setChange(e.target.value)} hint={unit === "°C" ? "Below zero for cooler." : "Below zero for less."} />
              <Field label="Where the prediction is from" name="basis" defaultValue={entered?.basis} maxLength={300} required={change !== ""} />
            </div>
          )}
          {source === "simulations" && <Simulations project={project} runs={runs} onChange={setRuns} />}
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Cost" name="cost" type="number" min={0} step="any" defaultValue={old?.cost ?? undefined} />
            <Field label="Saved each year" name="saving" type="number" min={0} step="any" defaultValue={old?.yearly_saving ?? undefined} />
            <Field label="Upkeep each year" name="upkeep" type="number" min={0} step="any" defaultValue={old?.yearly_upkeep ?? undefined} />
          </div>
          <p className="text-muted-foreground text-sm">In the currency of the project's prices. These are your own numbers. Nothing here works out a saving from a temperature.</p>
        </div>
      </details>
      <Field label="Note" name="note" defaultValue={old?.note} maxLength={1000} hint="Such as sizes, species or products." />
      <ErrorMessage error={save.error} />
      <DialogFooter><Button type="submit" disabled={save.isPending}>{old ? "Save changes" : "Save intervention"}</Button></DialogFooter>
    </form>
  )
}

type Runs = { before: string; after: string; room: string }
function Simulations({ project, runs, onChange }: { project: string; runs: Runs; onChange: (runs: Runs) => void }) {
  const studies = useQuery(queries.studies(project))
  const finished = studies.data?.items.filter((job) => job.engine === "energy" && job.status === "completed") ?? []
  const rooms = (finished.find((job) => job.id === runs.before)?.summary.rooms ?? []) as { room_id: string; name: string }[]
  const options = [["", "Choose"], ...finished.map((job) => [job.id, `${job.design_name}, version ${job.design_revision}, ${dateTime(job.created_at)}`] as const)] as const
  if (studies.data && finished.length < 2) {
    return <p className="text-muted-foreground text-sm">This needs two finished studies of heat in rooms, one of the design without the intervention and one with it. Outdoor simulations give felt heat, not air temperature, so they can't be used here.</p>
  }
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <SelectField label="Simulated without it" value={runs.before} options={options} onChange={(before) => onChange({ ...runs, before, room: "" })} />
      <SelectField label="Simulated with it" value={runs.after} options={options} onChange={(after) => onChange({ ...runs, after })} />
      <SelectField label="Room" value={runs.room} options={[["", "Choose"], ...rooms.map((r) => [r.room_id, r.name] as const)]} onChange={(room) => onChange({ ...runs, room })} />
    </div>
  )
}
