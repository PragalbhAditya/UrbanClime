import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { Link, useParams, useSearchParams } from "react-router"
import { Empty, ErrorMessage, Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import type { XY } from "@/features/studio/plan"
import { VALIDATION } from "@/features/studio/results"
import type { Polygon } from "@/lib/geojson"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"
import { Choice } from "./choice"
import { amount, best, change, list, MOST_DESIGNS, standing, type Compared, type Measure, type Study } from "./compare"
import { PlanDrawing } from "./plan-drawing"
import { PricesDialog } from "./prices-dialog"
import { Suggestions } from "./suggestions"

type Project = Schemas["ProjectDetailOut"]
type Design = Schemas["DesignOut"]

export function ComparePage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const designs = useQuery(queries.designs(projectId))
  return (
    <Loaded query={project}>
      {(p) => <Loaded query={designs}>{({ items }) => <Compare project={p} designs={items} />}</Loaded>}
    </Loaded>
  )
}

function Compare({ project, designs }: { project: Project; designs: Design[] }) {
  const [search, setSearch] = useSearchParams()
  const oldestFirst = designs.toSorted((a, b) => a.created_at.localeCompare(b.created_at))
  const asked = search.getAll("design").filter((id) => designs.some((d) => d.id === id))
  const chosen = asked.length > 0 ? asked : oldestFirst.filter((d) => !d.archived_at).map((d) => d.id).slice(0, MOST_DESIGNS)
  const goals = search.getAll("goal")
  const show = (design: string[], goal = goals) => setSearch({ design, goal }, { replace: true })
  const comparison = useQuery({ ...queries.designComparison(project.id, chosen, goals), enabled: chosen.length > 0, placeholderData: keepPreviousData })
  const can = (action: Schemas["Action"]) => !project.archived_at && project.permissions.includes(action)
  const offered = oldestFirst.filter((d) => !d.archived_at || chosen.includes(d.id))
  const home = `/o/${project.organization_id}/projects/${project.id}`
  return (
    <>
      <div className="grid gap-3">
        <Link to={home} className="text-primary justify-self-start font-medium hover:underline">{project.name}</Link>
        <PageHeader title="Compare designs" intro="Side by side, using only results made under the same conditions.">
          {can("edit") && comparison.data && <PricesDialog project={project.id} data={comparison.data} />}
        </PageHeader>
      </div>
      {chosen.length === 0 ? (
        <Empty title="No designs yet"><p>Start one from the project page. Then copy it, change the copy, and compare the two here.</p></Empty>
      ) : (
        <>
          {offered.length > 2 && (
            <fieldset className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <legend className="float-left mr-5 font-medium">Designs</legend>
              {offered.map(({ id, name }) => {
                const on = chosen.includes(id)
                const next = on ? chosen.filter((c) => c !== id) : [...chosen, id]
                return (
                  <label key={id} className="flex items-center gap-2">
                    <input type="checkbox" className="accent-primary size-4" checked={on} disabled={next.length === 0 || next.length > MOST_DESIGNS} onChange={() => show(next)} />
                    {name}
                  </label>
                )
              })}
            </fieldset>
          )}
          <Loaded query={comparison}>
            {(data) => (
              <>
                {/* A failed refresh must not leave old numbers looking new. */}
                <ErrorMessage error={comparison.error} />
                {data.designs.length === 1 && <p className="text-muted-foreground max-w-prose">There is one design so far. Copy it on the project page, or make one from a suggestion below, to have something to compare it with.</p>}
                <DesignTable project={project} data={data} canRun={can("simulate")} />
                {data.designs.length > 1 && <Choice data={data} onGoals={(goal) => show(chosen, goal)} />}
                <Suggestions project={project} data={data} canMake={can("edit")} onMade={(id) => show([...chosen, id].slice(-MOST_DESIGNS))} />
                <p className="text-muted-foreground max-w-prose text-sm">
                  Nothing on this page checks a design against the law or shows that it will stand. A qualified architect and a structural engineer have to do that.
                </p>
              </>
            )}
          </Loaded>
        </>
      )}
    </>
  )
}

const FIRST = "bg-card sticky left-0 z-10 w-28 min-w-28 px-3 py-2.5 text-left align-top font-normal sm:w-64 sm:min-w-64 sm:px-4"

function DesignTable({ project, data, canRun }: { project: Project; data: Compared; canRun: boolean }) {
  const { designs, studies, measures } = data
  const names = Object.fromEntries(designs.map((d) => [d.id, d.name]))
  // A row nobody has a value for says nothing. The cost stays, because prices can be entered here.
  const rows = (study: string | null) => measures.filter((m) => m.study === study && (m.key === "build_cost" || m.values.some((v) => v !== null)))
  return (
    <div className="bg-card overflow-x-auto rounded-lg border">
      <table className="w-full border-collapse" aria-label="Designs compared">
        <thead>
          <tr className="border-b">
            <td className={FIRST} />
            {designs.map((d, i) => (
              <th key={d.id} scope="col" style={{ width: `${70 / designs.length}%` }} className="min-w-32 px-3 py-3 text-left align-top font-normal sm:px-4">
                <Plan project={project.id} design={d.id} name={d.name} />
                <Link to={`/o/${project.organization_id}/projects/${project.id}/designs/${d.id}`} className="text-primary mt-2 block font-semibold break-words hover:underline">{d.name}</Link>
                <span className="text-muted-foreground block text-sm">Version {d.revision}{i === 0 && designs.length > 1 && ". The others are set against it"}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows(null).map((m) => <Row key={m.key} measure={m} data={data} />)}
          {designs.some((d) => d.limits.length > 0) && (
            <tr className="border-t">
              <th scope="row" className={FIRST}>Your limits</th>
              {designs.map((d) => <td key={d.id} className="px-3 py-2.5 align-top sm:px-4"><Limits checks={d.limits} /></td>)}
            </tr>
          )}
        </tbody>
        {studies.map((study) => (
          <tbody key={study.study}>
            <tr className="bg-muted/60 border-t">
              <th scope="rowgroup" aria-label={study.title} colSpan={designs.length + 1} className="px-3 py-3 text-left font-normal sm:px-4">
                <StudyHead project={project} study={study} names={names} canRun={canRun} />
              </th>
            </tr>
            {rows(study.study).map((m) => <Row key={m.key} measure={m} data={data} />)}
          </tbody>
        ))}
      </table>
    </div>
  )
}

function Plan({ project, design, name }: { project: string; design: string; name: string }) {
  const drawn = useQuery(queries.design(project, design))
  const around = useQuery(queries.designSurroundings(project, design))
  if (!drawn.data || !around.data) return <div className="h-28" />
  return <PlanDrawing scene={drawn.data.scene} plot={((around.data.plot as Polygon | null)?.coordinates ?? []) as XY[][]} name={name} />
}

function Row({ measure, data }: { measure: Measure; data: Compared }) {
  const { key, label, unit, values } = measure
  const top = best(measure)
  return (
    <tr className="border-t">
      <th scope="row" className={FIRST}>{label}</th>
      {values.map((value, i) => {
        const said = [i > 0 && change(value, values[0], unit), top.includes(i) && "the best"].filter(Boolean).join(", ")
        return (
          <td key={data.designs[i]!.id} className="px-3 py-2.5 align-top sm:px-4">
            <span className={value === null ? "text-muted-foreground" : top.includes(i) ? "font-semibold" : ""}>{value === null ? "Not known" : amount(value, unit)}</span>
            {said && <span className="text-muted-foreground block text-sm">{said}</span>}
            {key === "coverage_percent" && <Outside m2={data.designs[i]!.amounts.outside_m2} />}
            {key === "build_cost" && value === null && <NoPrice names={data.designs[i]!.cost.missing} />}
          </td>
        )
      })}
    </tr>
  )
}

function Outside({ m2 }: { m2: number | null }) {
  if (!m2 || m2 < 0.1) return null
  return <span className="text-destructive block text-sm">{amount(m2, "m²")} stands outside the plot</span>
}

function NoPrice({ names }: { names: string[] }) {
  if (names.length === 0) return null
  return <span className="text-muted-foreground block text-sm">No price for {names.length > 2 ? `${names.length} things in it` : list(names)}</span>
}

function Limits({ checks }: { checks: Schemas["Check"][] }) {
  const open = checks.filter((c) => c.kept !== true)
  if (open.length === 0) return <>Keeps to {checks.length === 1 ? "it" : `all ${checks.length}`}</>
  return (
    <ul className="grid gap-1">
      {open.map((c) => (
        <li key={c.key} className={c.kept === false ? "text-destructive" : "text-muted-foreground"}>
          {c.label} {amount(c.limit, "")}: {c.value === null ? "not known" : `it is ${amount(c.value, "")}${c.where && ` in ${c.where}`}`}
        </li>
      ))}
    </ul>
  )
}

function StudyHead({ project, study, names, canRun }: { project: Project; study: Study; names: Record<string, string>; canRun: boolean }) {
  const { text, missing, like } = standing(study, names)
  const run = useAction(
    (body: Schemas["RunsIn"]) => call(http.POST("/api/v1/projects/{project_id}/comparison/runs", { params: { path: { project_id: project.id } }, body })),
    missing.length === 1 ? "The study has started" : `${missing.length} studies have started`,
  )
  const first = study.runs[0]!.design_id
  const title = study.title.charAt(0).toLowerCase() + study.title.slice(1)
  return (
    <div className="sticky left-3 grid w-[calc(100vw-4.5rem)] max-w-3xl justify-items-start gap-2 sm:left-4 lg:w-auto">
      <span className="font-semibold">{study.title}</span>
      <span>{text}</span>
      {canRun && like && missing.length > 0 && (
        <Button size="sm" variant="outline" className="h-auto min-h-8 text-left whitespace-normal" disabled={run.isPending} onClick={() => run.mutate({ like, design_ids: missing })}>
          Run {title} for {list(missing.map((id) => names[id]!))}
        </Button>
      )}
      {canRun && !like && (
        <Link to={`/o/${project.organization_id}/projects/${project.id}/designs/${first}`} className="text-primary font-medium hover:underline">Open {names[first]} to choose the conditions and run it</Link>
      )}
      {study.engine_name && <span className="text-muted-foreground text-sm">{study.engine_name} {study.engine_version}. {VALIDATION[study.validation]}.</span>}
    </div>
  )
}

