import { useQuery } from "@tanstack/react-query"
import { Plus, TriangleAlert } from "lucide-react"
import { lazy, Suspense, useRef, type ReactNode } from "react"
import { Link, useParams, useSearchParams } from "react-router"
import { ConfirmButton } from "@/components/confirm-button"
import { Empty, Loaded } from "@/components/feedback"
import { Fold, Points } from "@/components/fold"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { neat, VARIABLES, type Station } from "@/features/monitoring/stations"
import { TimeChart, type TimeLine } from "@/features/monitoring/time-chart"
import type { Polygon } from "@/lib/geojson"
import { wallTime } from "@/lib/sun"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"
import { InterventionForm } from "./intervention-form"
import { amountOf, days, KINDS, MEASURES, measureName, say, signed, type Intervention, type Result } from "./interventions"

const StationMap = lazy(() => import("@/features/monitoring/station-map"))
const [HERE, CONTROL] = ["#0f5c63", "#84939a"]
type Project = Schemas["ProjectDetailOut"]
type Ground = { project: Project; stations: Station[]; plot: Polygon | null; middle: [number, number] | null; canEdit: boolean }

export function InterventionsPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const site = useQuery(queries.site(projectId))
  const stations = useQuery(queries.stations(projectId))
  const interventions = useQuery(queries.interventions(projectId))
  return (
    <Loaded query={project}>
      {(data) => (
        <Loaded query={site}>
          {(saved) => (
            <Loaded query={stations}>
              {(found) => (
                <Loaded query={interventions}>
                  {({ items }) => (
                    <Interventions items={items} project={data} stations={found.items} plot={(saved?.boundary ?? null) as Polygon | null}
                      middle={(saved?.measurements.center ?? null) as [number, number] | null} canEdit={!data.archived_at && data.permissions.includes("edit")} />
                  )}
                </Loaded>
              )}
            </Loaded>
          )}
        </Loaded>
      )}
    </Loaded>
  )
}

function Interventions({ items, ...ground }: Ground & { items: Intervention[] }) {
  const { project, stations, plot, middle, canEdit } = ground
  const [search, setSearch] = useSearchParams()
  const chosen = items.find((i) => i.id === search.get("intervention")) ?? items[0]
  const choose = (id: string) => setSearch({ intervention: id }, { replace: true })
  const home = `/o/${project.organization_id}/projects/${project.id}`
  const add = (
    <InterventionForm project={project.id} stations={stations} plot={plot} middle={middle} onSaved={choose}>
      <Button><Plus aria-hidden />Add intervention</Button>
    </InterventionForm>
  )
  return (
    <>
      <div className="grid gap-3">
        <Link to={home} className="text-primary justify-self-start font-medium hover:underline">{project.name}</Link>
        <PageHeader title="Interventions" intro="Trees, roofs and shades that were really built, and whether the stations show that they cooled the place.">{canEdit && items.length > 0 && stations.length > 0 && add}</PageHeader>
      </div>
      {!chosen ? (
        stations.length === 0 ? (
          <Empty title="This needs a station first">
            <p>Checking an intervention needs a station beside it and another where nothing changes, both measuring for some weeks before the works begin.</p>
            <Button asChild variant="outline" className="text-foreground mt-3"><Link to={`${home}/stations`}>Open stations</Link></Button>
          </Empty>
        ) : (
          <Empty title="No interventions yet">
            <p>Record trees, a cool roof or a shade with the dates of the works. Days before and after are then compared with a place where nothing changed, so that the weather isn't mistaken for an effect.</p>
            {canEdit && <div className="text-foreground mt-3">{add}</div>}
          </Empty>
        )
      ) : (
        <div className="grid items-start gap-8 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <div className="grid gap-4">
            <div className="h-52 overflow-hidden rounded-lg border">
              <Suspense fallback={null}>
                <StationMap key={chosen.id} plot={plot} selected={chosen.id} pins={[
                  { id: chosen.id, name: chosen.name, at: [chosen.longitude, chosen.latitude], look: "bg-foreground" },
                  ...stations.filter((s) => [...chosen.treated, ...chosen.control].includes(s.id))
                    .map((s) => ({ id: s.id, name: s.name, at: [s.longitude, s.latitude] as [number, number], look: chosen.control.includes(s.id) ? "bg-[#84939a]" : "bg-primary" })),
                ]} />
              </Suspense>
            </div>
            <ul className="bg-card divide-y rounded-lg border" aria-label="Interventions">
              {items.map((i) => (
                <li key={i.id}>
                  <button type="button" aria-current={i.id === chosen.id} onClick={() => choose(i.id)} className="hover:bg-accent/60 aria-[current=true]:bg-accent grid w-full px-4 py-2.5 text-left">
                    <span className="truncate font-medium">{i.name}</span>
                    <span className="text-muted-foreground text-sm">{KINDS[i.kind]}, {days(i.works_from, i.works_to)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <Detail key={chosen.id} intervention={chosen} {...ground} />
        </div>
      )}
    </>
  )
}

function Detail({ intervention, project, stations, plot, middle, canEdit }: Ground & { intervention: Intervention }) {
  const { id, name } = intervention
  const gone = useRef(false) // every change refreshes what is on screen, but there is no result to ask for once this is deleted
  const remove = useAction(async () => {
    await call(http.DELETE("/api/v1/projects/{project_id}/interventions/{intervention_id}", { params: { path: { project_id: project.id, intervention_id: id } } }))
    gone.current = true
  }, "Intervention deleted")
  const result = useQuery({ ...queries.interventionResult(project.id, id), enabled: () => !gone.current })
  return (
    <article className="grid gap-8" aria-labelledby="intervention">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id="intervention" className="text-xl">{name}</h2>
          <p className="text-muted-foreground">{KINDS[intervention.kind]}. Works, {days(intervention.works_from, intervention.works_to)}.</p>
          {intervention.note && <p className="max-w-prose break-words">{intervention.note}</p>}
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            <InterventionForm project={project.id} intervention={intervention} stations={stations} plot={plot} middle={middle}><Button variant="outline" size="sm">Edit</Button></InterventionForm>
            <ConfirmButton size="sm" confirm="Delete intervention" onConfirm={() => remove.mutate()} disabled={remove.isPending} question={`Delete ${name}?`} consequence="The stations and everything they measured stay.">Delete</ConfirmButton>
          </div>
        )}
      </div>
      <Loaded query={result}>{(found) => <Findings intervention={intervention} result={found} />}</Loaded>
    </article>
  )
}

function Findings({ intervention, result }: { intervention: Intervention; result: Result }) {
  const { title, text } = say(result)
  const { warnings, predicted, finance } = result
  return (
    <>
      <section className="grid gap-4" aria-labelledby="verdict">
        <div className="grid gap-1">
          <h3 id="verdict" className="text-2xl leading-tight font-semibold">{title}</h3>
          <p className="max-w-prose">{text}</p>
        </div>
        {result.days.length > 0 && <Days intervention={intervention} result={result} />}
        {warnings.length > 0 && (
          <ul aria-label="What to keep in mind" className="border-destructive/40 bg-card grid gap-1 rounded-lg border p-4">
            {warnings.map((w) => <li key={w} className="flex gap-2"><TriangleAlert aria-hidden className="text-destructive mt-0.5 size-4 shrink-0" />{w}</li>)}
          </ul>
        )}
      </section>
      <Measures result={result} />
      {(predicted || finance) && (
        <div className="grid items-start gap-8 md:grid-cols-2">
          {predicted && (
            <section className="grid gap-1" aria-labelledby="predicted">
              <h3 id="predicted" className="font-semibold">Predicted beforehand</h3>
              <p className="text-xl font-semibold">{predicted.change === null ? "Not known until there are measured days" : amountOf(predicted.change, result.unit)}</p>
              <p className="text-muted-foreground text-sm break-words">Source: {predicted.source}. It isn't a measurement.</p>
            </section>
          )}
          {finance && <Money finance={finance} clear={result.verdict === "clear"} />}
        </div>
      )}
      <Method result={result} />
    </>
  )
}

function Days({ intervention, result }: { intervention: Intervention; result: Result }) {
  const { zone, unit, before, after } = result
  const start = (day: string) => wallTime(day, 0, zone).getTime()
  const name = measureName(result, result.measures[0]!.measure)
  const line = (key: "treated" | "control") => result.days.flatMap((d) => (d[key] === null ? [] : [{ at: start(d.date), value: d[key] }]))
  const lines: TimeLine[] = [{ name: "At the intervention", color: HERE, points: line("treated") }]
  if (line("control").length > 0) lines.push({ name: "Control", color: CONTROL, points: line("control") })
  return (
    <figure className="grid gap-2">
      <TimeChart label={`${name[0]!.toUpperCase()}${name.slice(1)}, day by day`} unit={unit} zone={zone} start={start(before.first)} end={wallTime(after.last, 24 * 60, zone).getTime()} step_s={86_400} lines={lines}
        mark={{ name: "Works", from: start(intervention.works_from), to: wallTime(intervention.works_to, 24 * 60, zone).getTime() }} />
      <figcaption className="text-muted-foreground text-sm">
        Measured {name}. Only days on which every station measured for at least 22 hours: {before.days} from {days(before.first, before.last)}, and {after.days} from {days(after.first, after.last)}.
      </figcaption>
    </figure>
  )
}

const span = (from: number | null, to: number | null) => (from === null || to === null ? "Not known" : `${neat(from)} to ${neat(to)}`)

function Measures({ result }: { result: Result }) {
  const { unit, measures } = result
  const controlled = result.stations.some((s) => s.control)
  return (
    <section className="grid gap-3" aria-labelledby="measures">
      <h3 id="measures" className="font-semibold">How each day changed ({unit})</h3>
      <div className="bg-card overflow-x-auto rounded-lg border">
        <Table aria-labelledby="measures">
          <TableHeader>
            <TableRow>
              <TableHead>Of each day</TableHead>
              <TableHead className="text-right">At the intervention</TableHead>
              {controlled && <TableHead className="text-right">Control</TableHead>}
              <TableHead className="text-right">{controlled ? "Against control" : "Change"}</TableHead>
              {controlled && <TableHead className="text-right">95% interval</TableHead>}
              {controlled && <TableHead className="text-right">Usual drift</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody className="tabular-nums">
            {measures.map((m, i) => (
              <TableRow key={m.measure}>
                <TableCell>{MEASURES[m.measure]}{i === 0 && <span className="text-muted-foreground">, chosen beforehand</span>}</TableCell>
                <TableCell className="text-right">{span(m.treated_before, m.treated_after)}</TableCell>
                {controlled && <TableCell className="text-right">{span(m.control_before, m.control_after)}</TableCell>}
                <TableCell className="text-right font-medium">{m.change === null ? "Not known" : signed(m.change)}</TableCell>
                {controlled && <TableCell className="text-right">{m.low === null || m.high === null ? "Not known" : `${signed(m.low)} to ${signed(m.high)}`}</TableCell>}
                {controlled && <TableCell className="text-right">{m.drift === null ? "Not known" : neat(m.drift)}</TableCell>}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <p className="text-muted-foreground max-w-prose text-sm">The result above rests on the first row only. The others are for context, since looking at several makes it likelier that one stands out by chance.{controlled && " Usual drift is how far two places move apart when nothing is built."}</p>
    </section>
  )
}

function Money({ finance, clear }: { finance: NonNullable<Result["finance"]>; clear: boolean }) {
  const amount = (value: number) => `${finance.currency} ${Math.round(value).toLocaleString("en-GB")}`
  const rows: [string, ReactNode][] = []
  if (finance.cost !== null) rows.push(["Cost", amount(finance.cost)])
  if (finance.yearly_saving !== null) rows.push(["Saved each year", amount(finance.yearly_saving)])
  if (finance.yearly_upkeep !== null) rows.push(["Upkeep each year", amount(finance.yearly_upkeep)])
  if (finance.payback_years !== null) rows.push(["Pays for itself in", `${neat(finance.payback_years)} ${finance.payback_years === 1 ? "year" : "years"}`])
  if (finance.cost_per_degree !== null) rows.push(["Cost for each degree cooler", amount(finance.cost_per_degree)])
  return (
    <section className="grid gap-2" aria-labelledby="money">
      <h3 id="money" className="font-semibold">Money</h3>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1">
        {rows.map(([term, value]) => <div key={term} className="contents"><dt className="text-muted-foreground">{term}</dt><dd className="font-medium tabular-nums">{value}</dd></div>)}
      </dl>
      <p className="text-muted-foreground text-sm">Estimated from your own numbers, without interest or price changes.{!clear && finance.cost !== null && " The cost for each degree needs a clear measured change."}</p>
    </section>
  )
}

function Method({ result }: { result: Result }) {
  const { placebo, environment, stations, unit } = result
  return (
    <section className="grid gap-3 border-t pt-5" aria-labelledby="method">
      <h3 id="method" className="font-semibold">How sure is this?</h3>
      {placebo && (
        <p className="max-w-prose">
          As a check, the time before the works was split in two and compared the same way. The difference moved by {signed(placebo.change)} {unit} ({signed(placebo.low)} to {signed(placebo.high)}), {result.verdict === "already_moving" ? "which is a clear change although nothing had been built" : "so no clear change where there should be none"}.
        </p>
      )}
      <Fold title="Limits"><Points items={result.limits} /></Fold>
      {environment.length > 0 && (
        <Fold title="Weather at the control">
          <Points items={environment.map((e) => `${VARIABLES[e.variable].title}: ${neat(e.before)} ${e.unit} on average before, ${neat(e.after)} ${e.unit} after`)} />
        </Fold>
      )}
      <Fold title="Stations">
        <Points items={stations.map((s) => `${s.name}: ${s.control ? "control" : "at the intervention"}, ${s.days} whole days`)} />
      </Fold>
      <Fold title="Method"><p className="text-muted-foreground">{result.method} An effect is called clear only if the interval excludes no change, it is larger than untouched places drift by themselves, and nothing was moving before the works.</p></Fold>
    </section>
  )
}
