import { useMutation, useQuery } from "@tanstack/react-query"
import { Download, Plus } from "lucide-react"
import { useId, useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { Empty, ErrorMessage, Loaded } from "@/components/feedback"
import { Field } from "@/components/field"
import { Fold, Points } from "@/components/fold"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { list, MOST_DESIGNS } from "@/features/comparison/compare"
import { bytes, dateTime, timeAgo } from "@/lib/format"
import { call, http, type Schemas } from "@/services/api"
import { isActive, queries, useAction } from "@/services/queries"

type Project = Schemas["ProjectDetailOut"]
type Report = Schemas["ReportOut"]
type Design = Schemas["DesignOut"]
type Part = NonNullable<Schemas["ReportIn"]["parts"]>[number]
type Settings = { prepared_for: string; designs: { id: string; name: string; revision: number }[] }

export function ReportsPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const reports = useQuery(queries.reports(projectId))
  return <Loaded query={project}>{(p) => <Loaded query={reports}>{(data) => <Reports project={p} data={data} />}</Loaded>}</Loaded>
}

function Reports({ project, data }: { project: Project; data: Schemas["ReportsOut"] }) {
  const [search] = useSearchParams()
  const canMake = !project.archived_at && project.permissions.includes("simulate")
  const making = canMake && search.has("new")
  const add = <Button asChild><Link to="?new"><Plus aria-hidden />New report</Link></Button>
  return (
    <>
      <div className="grid gap-3">
        <Link to={`/o/${project.organization_id}/projects/${project.id}`} className="text-primary justify-self-start font-medium hover:underline">{project.name}</Link>
        <PageHeader title="Reports" intro="A PDF to hand over and the numbers behind it, with the methods, assumptions and limits of every result.">
          {canMake && !making && data.items.length > 0 && add}
        </PageHeader>
      </div>
      {making && <ReportForm project={project} />}
      {data.items.length > 0 ? (
        <section className="grid gap-4" aria-label="Reports made">
          {data.items.map((r) => <ReportCard key={r.id} report={r} canMake={canMake} working={data.working} />)}
          {data.total > data.items.length && <p className="text-muted-foreground">These are the newest {data.items.length} of {data.total}.</p>}
        </section>
      ) : !making && (
        <Empty title="No reports yet">
          <p>A report describes the site, the designs and what the finished studies found. It takes a few seconds to write.</p>
          {canMake && <div className="mt-3">{add}</div>}
        </Empty>
      )}
    </>
  )
}

const STATUS: Record<Report["status"], string> = { queued: "Waiting", validating: "Checking the input", running: "Writing", completed: "Finished", failed: "It couldn't be written", cancelled: "Cancelled" } // prettier-ignore

function ReportCard({ report, canMake, working }: { report: Report; canMake: boolean; working: boolean }) {
  const title = useId()
  const path = { params: { path: { project_id: report.project_id, job_id: report.id } } }
  const cancel = useAction(() => call(http.POST("/api/v1/projects/{project_id}/reports/{job_id}/cancel", path)), "Report cancelled")
  const retry = useAction(() => call(http.POST("/api/v1/projects/{project_id}/reports/{job_id}/retry", path)), "Report started again")
  const settings = report.settings as unknown as Settings
  const { pages, findings = [] } = report.summary as unknown as { pages?: number; findings?: string[] }
  const active = isActive(report.status)
  const done = report.status === "completed"
  const facts = [
    settings.prepared_for && `Prepared for ${settings.prepared_for}`,
    pages && `${pages} pages`,
  ].filter(Boolean)
  return (
    <article aria-labelledby={title} className="bg-card grid gap-3 rounded-lg border p-5">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="grid min-w-0 gap-0.5">
          <h2 id={title} className="break-words">{report.title}</h2>
          <p className="break-words">{list(settings.designs.map((d) => `${d.name} (version ${d.revision})`))}</p>
          <p className="text-muted-foreground text-sm break-words">
            {facts.length > 0 && `${facts.join(", ")}. `}Made <time dateTime={report.created_at} title={dateTime(report.created_at)}>{timeAgo(report.created_at)}</time>
            {report.asked_by && ` by ${report.asked_by}`}.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(["report.pdf", "data.zip"] as const).map((name) => {
            const file = report.outputs.find((o) => o.name === name)
            return file && (
              <Button key={name} asChild variant={name === "report.pdf" ? "default" : "outline"}>
                <a href={`/api/v1/projects/${report.project_id}/reports/${report.id}/download/${name}`}>
                  <Download aria-hidden />Download {name === "report.pdf" ? "PDF" : "data"}, {bytes(file.size_bytes)}
                </a>
              </Button>
            )
          })}
          {canMake && active && <Button variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel</Button>}
          {canMake && !active && !done && <Button variant="outline" disabled={retry.isPending} onClick={() => retry.mutate()}>Make again</Button>}
        </div>
      </div>
      {!done && <p role="status" className={report.status === "failed" ? "text-destructive" : ""}>{STATUS[report.status]}{report.error ? `: ${report.error}` : "."}</p>}
      {active && <progress className="accent-primary h-2 w-full max-w-md" aria-label="Progress" max={1} value={report.progress} />}
      {active && !working && <p>The program that writes reports isn't running, so this waits until it is.</p>}
      {findings.length > 0 && <Fold title="What it found"><Points items={findings} /></Fold>}
      {report.warnings.length > 0 && <Fold title={`What it couldn't say (${report.warnings.length})`}><Points items={report.warnings} /></Fold>}
    </article>
  )
}

const PARTS: { key: Part; label: string; about: string }[] = [
  { key: "site", label: "Site", about: "Location, plot, surroundings, roads and plants" },
  { key: "architecture", label: "Architecture", about: "Views, floor plans, rooms, windows and materials" },
  { key: "climate", label: "Climate", about: "Sun, shadows, daylight, heat in rooms, cooling and comfort outdoors" },
  { key: "comparison", label: "Comparison of designs", about: "Differences, strengths and weaknesses, costs" },
]

function ReportForm({ project }: { project: Project }) {
  const designs = useQuery(queries.designs(project.id))
  return (
    <Loaded query={designs}>
      {({ items }) => {
        const open = items.filter((d) => !d.archived_at).toSorted((a, b) => a.created_at.localeCompare(b.created_at))
        if (open.length === 0) return <Empty title="No designs yet"><p>A report is about a design. Start one from the project page, then come back.</p></Empty>
        return <Fields project={project} designs={open} />
      }}
    </Loaded>
  )
}

function Fields({ project, designs }: { project: Project; designs: Design[] }) {
  const navigate = useNavigate()
  const id = useId()
  const [title, setTitle] = useState(project.name)
  const [client, setClient] = useState("")
  const [introduction, setIntroduction] = useState("")
  const [main, setMain] = useState(designs[0]!.id)
  const [others, setOthers] = useState(() => designs.slice(1, MOST_DESIGNS).map((d) => d.id))
  const [left, setLeft] = useState<Part[]>([])
  const chosen = [main, ...designs.map((d) => d.id).filter((d) => d !== main && others.includes(d))]
  const names = Object.fromEntries(designs.map((d) => [d.id, d.name]))
  const offered = PARTS.filter((p) => p.key !== "comparison" || chosen.length > 1)
  const parts = offered.map((p) => p.key).filter((p) => !left.includes(p))
  const make = useMutation({
    mutationFn: () =>
      call(http.POST("/api/v1/projects/{project_id}/reports", {
        params: { path: { project_id: project.id } },
        body: { title, prepared_for: client, introduction, design_ids: chosen, parts },
      })),
    onSuccess: () => void navigate("?", { replace: true }),
  })
  return (
    <section aria-labelledby={`${id}-new`} className="bg-card grid gap-5 rounded-lg border p-5">
      <h2 id={`${id}-new`}>New report</h2>
      <form className="grid items-start gap-x-10 gap-y-6 lg:grid-cols-2" onSubmit={(e) => { e.preventDefault(); make.mutate() }}>
        <div className="grid gap-5">
          <Field label="Title" value={title} maxLength={120} required onChange={(e) => setTitle(e.target.value)} />
          <Field label="Prepared for" value={client} maxLength={120} hint="Optional. It stands on the cover." onChange={(e) => setClient(e.target.value)} />
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-intro`}>Introduction</Label>
            <Textarea id={`${id}-intro`} value={introduction} maxLength={2000} rows={4} aria-describedby={`${id}-hint`} onChange={(e) => setIntroduction(e.target.value)} />
            <p id={`${id}-hint`} className="text-muted-foreground text-sm">Optional. Your own words, printed at the start of the summary.</p>
          </div>
        </div>
        <div className="grid gap-5">
          {designs.length > 1 && (
            <>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-main`}>Main design</Label>
                <NativeSelect id={`${id}-main`} value={main} onChange={(e) => { setOthers([...others.filter((d) => d !== e.target.value), main]); setMain(e.target.value) }}>
                  {designs.map((d) => <NativeSelectOption key={d.id} value={d.id}>{d.name}</NativeSelectOption>)}
                </NativeSelect>
                <p className="text-muted-foreground text-sm">It is on the cover, and the others are set against it.</p>
              </div>
              <fieldset className="grid gap-2">
                <legend className="mb-1.5 font-medium">Other designs</legend>
                {designs.filter((d) => d.id !== main).map((d) => (
                  <Tick key={d.id} label={d.name} checked={others.includes(d.id)} disabled={!others.includes(d.id) && chosen.length >= MOST_DESIGNS}
                    onChange={(on) => setOthers(on ? [...others, d.id] : others.filter((o) => o !== d.id))} />
                ))}
              </fieldset>
            </>
          )}
          <fieldset className="grid gap-2">
            <legend className="mb-1.5 font-medium">Chapters</legend>
            {PARTS.map(({ key, label, about }) => {
              const possible = offered.some((p) => p.key === key)
              return <Tick key={key} label={label} about={possible ? about : "Needs at least two designs"} checked={parts.includes(key)} disabled={!possible} onChange={(on) => setLeft(on ? left.filter((p) => p !== key) : [...left, key])} />
            })}
            <p className="text-muted-foreground text-sm">A summary and an appendix with sources, methods, settings and limits are always in it.</p>
          </fieldset>
        </div>
        <div className="grid gap-5 lg:col-span-2">
          <Inside project={project} designs={chosen} names={names} />
          <ErrorMessage error={make.error} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={make.isPending || parts.length === 0}>Make the report</Button>
            <Button asChild variant="outline"><Link to="?">Close</Link></Button>
          </div>
        </div>
      </form>
    </section>
  )
}

function Tick({ label, about, checked, disabled, onChange }: { label: string; about?: string; checked: boolean; disabled?: boolean; onChange: (on: boolean) => void }) {
  const id = useId()
  return (
    <div className="flex items-start gap-2">
      <input id={id} type="checkbox" className="accent-primary mt-1 size-4 shrink-0" checked={checked} disabled={disabled} aria-describedby={about ? `${id}-about` : undefined} onChange={(e) => onChange(e.target.checked)} />
      <div className="min-w-0">
        <label htmlFor={id} className="break-words">{label}</label>
        {about && <p id={`${id}-about`} className="text-muted-foreground text-sm">{about}</p>}
      </div>
    </div>
  )
}

const STATE: Record<Schemas["ComparedRunOut"]["state"], string> = {
  used: "Goes in", other_conditions: "Shown, not compared", older_version: "Left out: an older version", running: "Still running", none: "Not calculated",
} // prettier-ignore

/** What the report will be able to say, before anybody writes it. */
function Inside({ project, designs, names }: { project: Project; designs: string[]; names: Record<string, string> }) {
  const known = useQuery(queries.designComparison(project.id, designs, []))
  const compare = `/o/${project.organization_id}/projects/${project.id}/compare?${designs.map((d) => `design=${d}`).join("&")}`
  return (
    <Loaded query={known}>
      {({ studies }) => {
        const old = studies.filter((s) => s.again && s.runs.some((r) => r.state === "used" || r.state === "other_conditions"))
        const gaps = old.length > 0 || studies.some((s) => s.runs.some((r) => r.state !== "used"))
        return (
          <div className="grid gap-2">
            <h3 className="font-medium">Results that go in</h3>
            <div className="overflow-x-auto rounded-md border">
              <Table aria-label="Results that go in">
                <TableHeader>
                  <TableRow><TableHead>Study</TableHead>{designs.map((d) => <TableHead key={d} className="min-w-24 whitespace-normal">{names[d]}</TableHead>)}</TableRow>
                </TableHeader>
                <TableBody>
                  {studies.map((s) => (
                    <TableRow key={s.study}>
                      <TableHead scope="row" className="min-w-28 py-2 font-normal whitespace-normal">{s.title}</TableHead>
                      {designs.map((d) => {
                        const state = s.runs.find((r) => r.design_id === d)?.state ?? "none"
                        return <TableCell key={d} className={state === "used" ? "" : "text-muted-foreground whitespace-normal"}>{STATE[state]}</TableCell>
                      })}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            {old.length > 0 && <p className="max-w-prose text-sm">{list(old.map((s) => s.title))} {old.length === 1 ? "was" : "were"} calculated before the plot or its surroundings last changed.</p>}
            {gaps && <p className="text-muted-foreground max-w-prose text-sm">You can make the report now, and it will say what is missing or out of date. To put that right, <Link to={compare} className="text-primary font-medium hover:underline">run the studies on the comparison page</Link> first.</p>}
          </div>
        )
      }}
    </Loaded>
  )
}
