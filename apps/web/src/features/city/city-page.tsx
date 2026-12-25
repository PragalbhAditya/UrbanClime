import { useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { lazy, Suspense, useMemo, useState, type ReactNode } from "react"
import { Link, useParams, useSearchParams } from "react-router"
import { Empty, ErrorMessage, Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOptGroup, NativeSelectOption } from "@/components/ui/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { neat, type Station } from "@/features/monitoring/stations"
import { VALIDATION } from "@/features/studio/results"
import { bytes, timeAgo } from "@/lib/format"
import type { Polygon } from "@/lib/geojson"
import { call, http, type Schemas } from "@/services/api"
import { isActive, queries, useAction } from "@/services/queries"
import { against, cellAt, cellColor, count, COVER, css, LAYERS, layerOf, monthsAndYears, pixelAt, scaleOf, WHEN, yearsName, type Cell, type CellFile, type Dataset, type LayerName, type Point, type Summary } from "./city"
import { paint, readNumbers, readPhoto } from "./picture"
import { StudyForm } from "./study-form"

const CityMap = lazy(() => import("./city-map")) // the map library is large
type Job = Schemas["HeatMapOut"]
type Project = Schemas["ProjectDetailOut"]

export function CityPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const site = useQuery(queries.site(projectId))
  const studies = useQuery(queries.heatMaps(projectId))
  return (
    <Loaded query={project}>
      {(p) => <Loaded query={site}>{(s) => <Loaded query={studies}>{({ items, working }) => <Studies project={p} site={s} jobs={items} working={working} />}</Loaded>}</Loaded>}
    </Loaded>
  )
}

function Studies({ project, site, jobs, working }: { project: Project; site: Schemas["SiteOut"] | null; jobs: Job[]; working: boolean }) {
  const [search, setSearch] = useSearchParams()
  const canRun = !project.archived_at && project.permissions.includes("simulate")
  const asked = search.get("study")
  const open = (study: string) => setSearch(study ? { study } : {}, { replace: true })
  const job = jobs.find((j) => j.id === asked) ?? jobs[0]
  const plot = (site?.boundary ?? null) as Polygon | null
  const middle = (site?.measurements.center ?? null) as Point | null
  const asking = asked === "new" && canRun
  const add = <Button onClick={() => open("new")}><Plus aria-hidden />New study</Button>
  return (
    <>
      <div className="grid gap-3">
        <Link to={`/o/${project.organization_id}/projects/${project.id}`} className="text-primary justify-self-start font-medium hover:underline">{project.name}</Link>
        <PageHeader title="City heat" intro="Which ground gets hottest, who lives there and what has changed, from open satellite images.">{canRun && !asking && job && add}</PageHeader>
      </div>
      {asking ? (
        <StudyForm project={project.id} plot={plot} middle={middle} onStarted={open} onCancel={job && (() => open(""))} />
      ) : !job ? (
        <Empty title="No studies yet">
          <p>Choose an area and some hot months. The study reads the satellite images of those months, which takes a few minutes.</p>
          {canRun && <div className="text-foreground mt-3">{add}</div>}
        </Empty>
      ) : (
        <>
          {jobs.length > 1 && (
            <div className="flex flex-wrap items-center gap-2">
              <Label htmlFor="study">Study</Label>
              <NativeSelect id="study" className="bg-card max-w-full" value={job.id} onChange={(e) => open(e.target.value)}>
                {jobs.map((j) => <NativeSelectOption key={j.id} value={j.id}>{j.name}, {period(j)}, {j.status === "completed" ? timeAgo(j.created_at) : STATUS[j.status]}</NativeSelectOption>)}
              </NativeSelect>
            </div>
          )}
          {job.status === "completed" ? <Finished key={job.id} project={project} job={job} plot={plot} middle={middle} /> : <Unfinished job={job} canRun={canRun} working={working} onRepeated={open} />}
        </>
      )}
    </>
  )
}

const STATUS: Record<Job["status"], string> = { queued: "waiting", validating: "being checked", running: "running", completed: "finished", failed: "failed", cancelled: "cancelled" } // prettier-ignore
const period = (job: Job) => monthsAndYears(job.settings.months as [number, number], job.settings.years as [number, number])

function Unfinished({ job, canRun, working, onRepeated }: { job: Job; canRun: boolean; working: boolean; onRepeated: (id: string) => void }) {
  const path = { params: { path: { project_id: job.project_id, job_id: job.id } } }
  const cancel = useAction(() => call(http.POST("/api/v1/projects/{project_id}/heat-maps/{job_id}/cancel", path)), "Study cancelled")
  const retry = useAction(async () => onRepeated((await call(http.POST("/api/v1/projects/{project_id}/heat-maps/{job_id}/retry", path))).id), "Study started again")
  const active = isActive(job.status)
  return (
    <section aria-labelledby="progress" className="bg-card grid max-w-2xl gap-3 rounded-lg border p-5">
      <h2 id="progress">{job.name}, {period(job)}</h2>
      <p role="status">{active ? `The study is ${STATUS[job.status]}. You can leave this page.` : `The study ${job.status === "failed" ? "failed" : "was cancelled"}.`}</p>
      {active && <progress className="accent-primary h-2 w-full" aria-label="Progress" max={1} value={job.progress} />}
      {active && !working && <p>The city heat worker isn't running, so the study waits until it is.</p>}
      {job.error && <p className="text-destructive">{job.error}</p>}
      {canRun && (active ? <Button variant="outline" className="justify-self-start" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel study</Button>
        : <Button variant="outline" className="justify-self-start" disabled={retry.isPending} onClick={() => retry.mutate()}>Run again</Button>)}
    </section>
  )
}

/** What was asked for further down is shown up on the map. */
const toMap = () => document.getElementById("map")?.scrollIntoView?.() // not in jsdom

type Place = { plot: Polygon | null; middle: Point | null }
function Finished({ project, job, ...place }: { project: Project; job: Job } & Place) {
  const dataset = useQuery(queries.heatMapFile(project.id, job.id, "dataset.json"))
  const cells = useQuery(queries.heatMapFile(project.id, job.id, "cells.geojson"))
  return <Loaded query={dataset}>{(d) => <Loaded query={cells}>{(c) => <Results project={project} job={job} dataset={d} cells={c} {...place} />}</Loaded>}</Loaded>
}

function Results({ project, job, dataset, cells, plot, middle }: { project: Project; job: Job; dataset: Dataset; cells: CellFile } & Place) {
  const summary = job.summary as unknown as Summary
  const stations = useQuery(queries.stations(project.id))
  const home = middle && cellAt(cells, middle, summary.cell_m)
  const [layer, setLayer] = useState<LayerName>("surface_temperature_c")
  const [chosen, setChosen] = useState<string | null>(home?.properties.id ?? null)
  const cell = cells.features.find((f) => f.properties.id === chosen) ?? null
  const inside = (stations.data?.items ?? []).flatMap((station): Beside[] => {
    if (station.placement !== "outdoors" || station.state === "retired") return []
    const near = cellAt(cells, [station.longitude, station.latitude], summary.cell_m)
    return near ? [{ station, cell: near.properties }] : []
  })
  const show = (name: LayerName) => (setLayer(name), toMap())
  const choose = (id: string) => (setChosen(id), toMap())
  return (
    <>
      {job.warnings.length > 0 && <ul className="border-destructive/40 bg-card grid gap-1 rounded-lg border p-4">{job.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      <MapAndLegend project={project.id} job={job} dataset={dataset} cells={cells} summary={summary} layer={layer} onLayer={setLayer} chosen={cell} onChoose={setChosen} plot={plot}
        pins={inside.map(({ station: s }) => ({ name: s.name, at: [s.longitude, s.latitude] }))} />
      {cell ? <AboutCell cell={cell.properties} summary={summary} home={cell === home} /> : <p className="text-muted-foreground">Click the map to see one cell's numbers.</p>}
      {inside.length > 0 && <Stations project={project} beside={inside} />}
      <div className="grid items-start gap-8 lg:grid-cols-2">
        <First cells={cells} summary={summary} onChoose={choose} onShow={() => show("priority")} />
        <div className="grid gap-8">
          <People summary={summary} />
          <Cover summary={summary} />
        </div>
      </div>
      {summary.history && <History history={summary.history} summary={summary} onShow={() => show("change_c")} />}
      <Record project={project.id} job={job} dataset={dataset} />
    </>
  )
}

const named = (layer: LayerName, { history }: Summary) => (layer === "change_c" && history ? `Change since ${history.years.join("–")}` : layerOf(layer).title)

function MapAndLegend({ project, job, dataset, cells, summary, layer, onLayer, chosen, onChoose, plot, pins }: {
  project: string; job: Job; dataset: Dataset; cells: CellFile; summary: Summary; layer: LayerName; onLayer: (layer: LayerName) => void
  chosen: CellFile["features"][0] | null; onChoose: (id: string | null) => void; plot: Polygon | null; pins: { name: string; at: Point }[]
}) { // prettier-ignore
  const [strength, setStrength] = useState(0.8)
  const [at, setAt] = useState<Point | null>(null)
  const { from, read, unit } = layerOf(layer)
  const { view } = dataset
  const file = from === "photo" ? { file: view.picture, scale: 0 } : view.layers.find((l) => l.variable === layer)
  const address = (name: string) => `/api/v1/projects/${project}/heat-maps/${job.id}/outputs/${name}`
  const numbers = useQuery({ queryKey: ["heat-map-picture", job.id, file?.file], queryFn: () => readNumbers(address(file!.file), file!.scale), enabled: from === "pixels" && !!file, staleTime: Infinity })
  const photo = useQuery({ queryKey: ["heat-map-photo", job.id], queryFn: () => readPhoto(address(view.picture)), enabled: from === "photo", staleTime: Infinity })
  const overlay = useMemo(() => {
    const { from } = layerOf(layer)
    const canvas = from === "photo" ? photo.data : from === "pixels" && numbers.data ? paint(numbers.data, layer, scaleOf(layer, summary)) : null
    return canvas ? { canvas, bounds: dataset.view.bounds } : null
  }, [photo.data, numbers.data, layer, summary, dataset])
  const colored = useMemo(() => {
    if (layerOf(layer).from !== "cells") return null
    const features = cells.features.flatMap((f) => {
      const color = cellColor(layer, f.properties, summary)
      return color ? [{ type: "Feature" as const, geometry: f.geometry, properties: { color } }] : []
    })
    return { type: "FeatureCollection" as const, features }
  }, [cells, layer, summary])

  const under = at && cellAt(cells, at, summary.cell_m)?.properties
  const value = !at ? undefined : from === "pixels" ? numbers.data?.values[pixelAt({ ...view, ...numbers.data }, at)] : (under?.[layer as keyof Cell] as number | null | undefined)
  const reading = !at || from === "photo" ? "" : value === undefined || value === null || Number.isNaN(value) ? "Nothing known here" : read(value, under ?? undefined)
  const layers = (Object.keys(LAYERS) as LayerName[]).filter((l) => l !== "change_c" || summary.history)
  return (
    <section id="map" aria-label="Map" className="grid scroll-mt-4 gap-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex items-center gap-2">
          <Label htmlFor="layer">Show</Label>
          <NativeSelect id="layer" className="bg-card" value={layer} onChange={(e) => onLayer(e.target.value as LayerName)}>
            {(["Heat", "People", "Land"] as const).map((name) => (
              <NativeSelectOptGroup key={name} label={name}>
                {layers.filter((l) => layerOf(l).group === name).map((l) => <NativeSelectOption key={l} value={l}>{named(l, summary)}</NativeSelectOption>)}
              </NativeSelectOptGroup>
            ))}
          </NativeSelect>
        </div>
        <label className="flex items-center gap-2">
          Strength
          <input type="range" className="accent-primary w-28" min={0.2} max={1} step={0.05} value={strength} onChange={(e) => setStrength(Number(e.target.value))} />
        </label>
      </div>
      <div className="h-96 overflow-hidden rounded-lg border lg:h-[34rem]">
        <Suspense fallback={null}>
          <CityMap box={view.bounds} overlay={overlay} cells={colored} strength={strength} chosen={chosen?.geometry ?? null} plot={plot} pins={pins} onPoint={setAt}
            onPick={(place) => onChoose(cellAt(cells, place, summary.cell_m)?.properties.id ?? null)} />
        </Suspense>
      </div>
      <ErrorMessage error={numbers.error ?? photo.error} />
      <figure aria-labelledby="legend" className="bg-card grid gap-x-10 gap-y-3 rounded-lg border p-4 md:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
        <div className="grid content-start gap-1.5">
          <figcaption id="legend" className="text-base font-medium">{named(layer, summary)}</figcaption>
          <Colors layer={layer} summary={summary} />
          <p>{unit}</p>
        </div>
        <div className="grid content-start gap-1.5 text-sm">
          <p role="status" className="min-h-6 text-base font-medium tabular-nums">{reading}</p>
          <p>{WHEN[layer] ?? `${monthsAndYears(dataset.asked.months, summary.years)}, ${summary.passes} clear mornings at about ${summary.local_time}`}{layer === "change_c" && summary.history && `, against ${summary.history.passes} in ${yearsName(summary.history.years)}`}{layer === "priority" && `. Residents: ${WHEN.people_per_km2?.toLowerCase()}`}</p>
          <Source dataset={dataset} layer={layer} pixels={from !== "cells"} />
          <p className="text-muted-foreground">{layerOf(layer).not}</p>
        </div>
      </figure>
    </section>
  )
}

function Source({ dataset, layer, pixels }: { dataset: Dataset; layer: LayerName; pixels: boolean }) {
  const about = dataset.variables.find((v) => v.name === (layer === "picture" ? "ndvi" : layer))
  const credits = dataset.sources.filter((s) => about?.source.includes(s.name)).map((s) => s.credit)
  // The files describe cells. A picture has the pixels that the cells were made from.
  const fine = layer === "land_cover" ? "10 m pixels" : layer === "surface_temperature_c" ? "30 m pixels, though the thermal camera itself sees about 100 m" : "30 m pixels"
  return <p className="break-words">{pixels ? fine : about?.resolution}. {credits.join(". ")}</p>
}

const tick = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 })
function Colors({ layer, summary }: { layer: LayerName; summary: Summary }) {
  const { swatches, beyond } = layerOf(layer)
  const scale = scaleOf(layer, summary)
  return (
    <>
      {scale && (
        <>
          <div className="h-3 rounded-sm border" style={{ background: `linear-gradient(to right, ${scale.ramp.map(css).join(", ")})` }} />
          <div className="flex justify-between tabular-nums">
            {scale.stops.map((stop, i) => <span key={stop}>{beyond === "both" && i === 0 && "≤ "}{beyond && i === scale.stops.length - 1 && "≥ "}{tick.format(stop)}</span>)}
          </div>
        </>
      )}
      {swatches && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {swatches.map(({ label, color }) => <li key={label} className="flex items-center gap-1.5"><span aria-hidden className="size-3.5 rounded-sm border" style={{ background: css(color) }} />{label}</li>)}
        </ul>
      )}
    </>
  )
}

const list = (words: string[]) => (words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`)

function AboutCell({ cell, summary, home }: { cell: Cell; summary: Summary; home: boolean }) {
  const { surface_temperature_c: surface, relative_temperature_c: relative, change_c: change } = cell
  const reasons = [cell.hottest && "the hottest quarter", cell.most_people && "the most populated quarter", cell.least_green && "the least green quarter"].filter((r) => r !== false)
  const covers = Object.entries(COVER).map(([key, label]) => [label, cell[key as "trees"]] as const).filter(([, share]) => share >= 1).sort((a, b) => b[1] - a[1])
  return (
    <section aria-labelledby="cell" className="grid gap-3">
      <div>
        <h2 id="cell">Cell {cell.id}</h2>
        {home && <p className="text-muted-foreground">Your plot is in this cell.</p>}
      </div>
      <dl className="bg-card grid gap-x-10 gap-y-4 rounded-lg border p-5 sm:grid-cols-2 lg:grid-cols-4">
        <Fact term="Surface temperature">
          {surface === null || relative === null ? "Mostly water, or no clear view" : <><strong className="text-xl font-semibold">{surface.toFixed(1)} °C</strong><br />{against(relative)} typical land, over {cell.looks} mornings</>}
        </Fact>
        {summary.history && (
          <Fact term={`Change since ${summary.history.years.join("–")}`}>
            {change === null || change === undefined ? "Not known" : <>{cell.change_clear ? <strong className="text-xl font-semibold">{Math.abs(change).toFixed(1)} °C {change > 0 ? "hotter" : "cooler"}</strong> : "No clear change"}<br />{signed(change)} ± {cell.change_error_c?.toFixed(1)} °C against typical land</>}
          </Fact>
        )}
        <Fact term="Residents, modelled"><strong className="text-xl font-semibold">{count(cell.people)}</strong></Fact>
        <Fact term="Ground, 2021">{covers.map(([label, share]) => `${label} ${Math.round(share)}%`).join(", ") || "Not known"}</Fact>
        {reasons.length > 0 && <p className="sm:col-span-2 lg:col-span-4">Of the cells where people live, this is among {list(reasons)}.</p>}
      </dl>
    </section>
  )
}
const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}`
const Fact = ({ term, children }: { term: string; children: ReactNode }) => <div><dt className="text-muted-foreground">{term}</dt><dd>{children}</dd></div>

type Beside = { station: Station; cell: Cell }
function Stations({ project, beside }: { project: Project; beside: Beside[] }) {
  return (
    <section aria-labelledby="stations-here" className="grid gap-3">
      <h2 id="stations-here">Stations in this area</h2>
      <div className="bg-card overflow-x-auto rounded-lg border">
        <Table aria-labelledby="stations-here">
          <TableHeader><TableRow><TableHead>Station</TableHead><TableHead>Air, measured there last</TableHead><TableHead>Surface of its cell, from space</TableHead></TableRow></TableHeader>
          <TableBody>
            {beside.map(({ station, cell }) => {
              const air = station.latest.find((l) => l.variable === "air_temperature")
              return (
                <TableRow key={station.id}>
                  <TableCell><Link className="text-primary font-medium hover:underline" to={`/o/${project.organization_id}/projects/${project.id}/stations?station=${station.id}`}>{station.name}</Link></TableCell>
                  <TableCell>{air ? `${neat(air.value)} °C, ${timeAgo(air.at)}` : "Nothing yet"}</TableCell>
                  <TableCell>{cell.relative_temperature_c === null ? "Not known" : `${against(cell.relative_temperature_c)} typical land`}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>
      <p className="text-muted-foreground max-w-prose text-sm">Air and surfaces have different temperatures, and these are from different times, so they can't be compared directly. Two or more stations show whether hotter ground also means hotter air here.</p>
    </section>
  )
}

function First({ cells, summary, onChoose, onShow }: { cells: CellFile; summary: Summary; onChoose: (id: string) => void; onShow: () => void }) {
  const [all, setAll] = useState(false)
  const first = cells.features.map((f) => f.properties).filter((c) => c.priority === 3).sort((a, b) => b.people - a.people)
  return (
    <section aria-labelledby="first" className="grid content-start gap-3">
      <h2 id="first">Where to look first</h2>
      <p className="max-w-prose">
        {count(summary.priority_cells)} cells with {count(summary.priority_people)} people are at once in the hottest, the most populated and the least green quarter of lived-in cells. <button type="button" className="text-primary font-medium hover:underline" onClick={onShow}>Show them on the map</button>
      </p>
      {first.length > 0 && (
        <div className="bg-card overflow-x-auto rounded-lg border">
          <Table aria-label="Cells to look at first, most people first">
            <TableHeader><TableRow><TableHead>Cell</TableHead><TableHead className="text-right">People</TableHead><TableHead className="text-right">Against typical land</TableHead><TableHead className="text-right">Trees</TableHead></TableRow></TableHeader>
            <TableBody>
              {first.slice(0, all ? undefined : 10).map((c) => (
                <TableRow key={c.id}>
                  <TableCell><button type="button" className="text-primary font-medium hover:underline" onClick={() => onChoose(c.id)}>{c.id}</button></TableCell>
                  <TableCell className="text-right">{count(c.people)}</TableCell>
                  <TableCell className="text-right">{signed(c.relative_temperature_c!)} °C</TableCell>
                  <TableCell className="text-right">{Math.round(c.trees)}%</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {first.length > 10 && <Button variant="outline" size="sm" className="justify-self-start" onClick={() => setAll(!all)}>{all ? "Show the first 10" : `Show all ${first.length}`}</Button>}
      <p className="text-muted-foreground max-w-prose text-sm">{layerOf("priority").not}</p>
    </section>
  )
}

const band = (from: number | null, to: number | null) =>
  from === null && to === null ? "No clear view, or mostly water" : from === null ? `More than ${-to!} °C cooler` : to === null ? `More than ${from} °C hotter` : from < 0 ? `${to === 0 ? "Up to" : `${-to} to`} ${-from} °C cooler` : `${from === 0 ? "Up to" : `${from} to`} ${to} °C hotter`

function People({ summary }: { summary: Summary }) {
  const most = Math.max(...summary.exposure.map((e) => e.people), 1)
  const known = summary.exposure.filter((e) => e.from_c !== null || e.to_c !== null).reverse()
  const rest = summary.exposure.filter((e) => e.from_c === null && e.to_c === null && e.people > 0)
  return (
    <section aria-labelledby="people" className="grid gap-3">
      <h2 id="people">Who lives with it</h2>
      <Table className="bg-card rounded-lg border" aria-label="People by surface heat against typical land">
        <TableHeader><TableRow><TableHead>Surface, against typical land</TableHead><TableHead className="text-right">People</TableHead><TableHead className="w-1/4"><span className="sr-only">Compared</span></TableHead></TableRow></TableHeader>
        <TableBody>
          {[...known, ...rest].map(({ from_c, to_c, people }) => (
            <TableRow key={`${from_c}/${to_c}`}>
              <TableCell>{band(from_c, to_c)}</TableCell>
              <TableCell className="text-right">{count(people)}</TableCell>
              <TableCell><div aria-hidden className="bg-primary h-2.5 rounded-r-sm" style={{ width: `${(people / most) * 100}%` }} /></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-muted-foreground max-w-prose text-sm">{count(summary.people)} residents, modelled and not counted. It is the ground around their homes that is this hot, not their rooms.</p>
    </section>
  )
}

function Cover({ summary }: { summary: Summary }) {
  return (
    <section aria-labelledby="cover" className="grid gap-3">
      <h2 id="cover">What the ground is covered with</h2>
      <Table className="bg-card rounded-lg border" aria-labelledby="cover">
        <TableHeader><TableRow><TableHead>Cover, 2021</TableHead><TableHead className="text-right">Share</TableHead><TableHead className="text-right">Against typical land</TableHead></TableRow></TableHeader>
        <TableBody>
          {summary.by_cover.map((c) => (
            <TableRow key={c.cover}>
              <TableCell>{COVER[c.cover]}</TableCell>
              <TableCell className="text-right">{Math.round(c.area_share * 100)}%</TableCell>
              <TableCell className="text-right">{against(c.relative_temperature_c).replace(/ (than|as)$/, "")}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {summary.tree_m2_per_person !== null && <p className="text-muted-foreground max-w-prose text-sm">There are {neat(summary.tree_m2_per_person)} m² of tree cover for each resident. The temperatures are those of clear mornings at about {summary.local_time}. Buildings warm up slowly and stay warm at night, so later in the day the order can differ.</p>}
    </section>
  )
}

function History({ history, summary, onShow }: { history: NonNullable<Summary["history"]>; summary: Summary; onShow: () => void }) {
  const { compared, warmer, cooler } = history
  return (
    <section aria-labelledby="history" className="grid gap-3">
      <h2 id="history">What changed</h2>
      <div className="max-w-prose space-y-2">
        <p>
          Compared with {yearsName(history.years)}, {count(warmer)} cells became clearly hotter against the area's typical land and {count(cooler)} clearly cooler. {count(compared - warmer - cooler)} of {count(compared)} show no clear change. <button type="button" className="text-primary font-medium hover:underline" onClick={onShow}>Show the change on the map</button>
        </p>
        <p className="text-muted-foreground text-sm">Typical land itself was {neat(history.typical_land_c)} °C on the earlier mornings and {neat(summary.typical_land_c)} °C on the later ones. The weather of a few mornings decides that, so it is not a trend.</p>
      </div>
    </section>
  )
}

const FILES: Record<string, string> = {
  "cells.csv": "Every cell as a table (CSV)",
  "cells.geojson": "Every cell for mapping software (GeoJSON)",
  "layers_30m.tif": "Heat, vegetation and change in 30 m pixels (GeoTIFF)",
  "land_cover_10m.tif": "Land cover in 10 m pixels (GeoTIFF)",
  "dataset.json": "The full record: images, sources, method and limits (JSON)",
  "README.txt": "What each file and column means (text)",
}

function Record({ project, job, dataset }: { project: string; job: Job; dataset: Dataset }) {
  return (
    <section aria-labelledby="record" className="grid gap-3">
      <h2 id="record">Data and method</h2>
      <p className="max-w-prose">{job.engine_name} {job.engine_version}. {VALIDATION[job.validation]}. Made by {job.asked_by ?? "someone who has left"}, {timeAgo(job.created_at)}.</p>
      <ul className="grid gap-1">
        {job.outputs.filter((o) => FILES[o.name]).map((o) => (
          <li key={o.name}><a className="text-primary font-medium hover:underline" href={`/api/v1/projects/${project}/heat-maps/${job.id}/outputs/${o.name}`} download>{FILES[o.name]}</a> <span className="text-muted-foreground">{bytes(o.size_bytes)}</span></li>
        ))}
      </ul>
      <Fold title="Limits"><Points items={[...dataset.assumptions, ...dataset.limits]} /></Fold>
      <Fold title="Sources and licences"><Points items={dataset.sources.map((s) => <>{s.credit}. {s.name}, {s.provider}. {s.licence}. {s.doi && <><a className="text-primary hover:underline" href={s.doi} target="_blank" rel="noreferrer">{s.doi.replace("https://doi.org/", "doi:")}</a>. </>}Read {s.accessed}.</>)} /></Fold>
      <Fold title="Formulas"><Points items={dataset.method.formulas} /></Fold>
    </section>
  )
}
const Fold = ({ title, children }: { title: string; children: ReactNode }) => <details className="max-w-prose"><summary className="cursor-pointer font-medium">{title}</summary><div className="pt-2">{children}</div></details>
const Points = ({ items }: { items: ReactNode[] }) => <ul className="text-muted-foreground grid list-disc gap-1.5 pl-5">{items.map((item, i) => <li key={i} className="break-words">{item}</li>)}</ul>
