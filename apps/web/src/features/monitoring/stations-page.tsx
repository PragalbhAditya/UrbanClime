import { useQuery } from "@tanstack/react-query"
import { Plus, TriangleAlert } from "lucide-react"
import { lazy, Suspense, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router"
import { ConfirmButton } from "@/components/confirm-button"
import { Empty, Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOptGroup, NativeSelectOption } from "@/components/ui/native-select"
import { dateTime, timeAgo } from "@/lib/format"
import type { Polygon } from "@/lib/geojson"
import { today, wallTime } from "@/lib/sun"
import { coordinates } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction, type Period } from "@/services/queries"
import { CalibrationForm, KeyDialog, StationForm } from "./station-forms"
import { every, neat, STATES, VARIABLES, type Station, type Variable } from "./stations"
import { moment, TimeChart, type TimeLine } from "./time-chart"

const StationMap = lazy(() => import("./station-map"))
type Site = Schemas["SiteOut"] | null
const [MEASURED, MODELLED] = ["#0f5c63", "#84939a"]

export function StationsPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const site = useQuery(queries.site(projectId))
  const stations = useQuery(queries.stations(projectId))
  return (
    <Loaded query={project}>
      {(data) => <Loaded query={site}>{(saved) => <Loaded query={stations}>{({ items }) => <Stations project={data} site={saved} stations={items} />}</Loaded>}</Loaded>}
    </Loaded>
  )
}

function Stations({ project, site, stations }: { project: Schemas["ProjectDetailOut"]; site: Site; stations: Station[] }) {
  const [search, setSearch] = useSearchParams()
  const [made, setMade] = useState<Schemas["DeviceKeyOut"] | null>(null)
  const canEdit = !project.archived_at && project.permissions.includes("edit")
  const chosen = stations.find((s) => s.id === search.get("station")) ?? stations[0]
  const choose = (id: string) => setSearch({ station: id }, { replace: true })
  const plot = (site?.boundary ?? null) as Polygon | null
  const middle = (site?.measurements.center ?? null) as [number, number] | null
  const added = (device: Schemas["DeviceKeyOut"]) => (setMade(device), choose(device.id))
  const add = (
    <StationForm project={project.id} plot={plot} middle={middle} onAdded={added}>
      <Button><Plus aria-hidden />Add station</Button>
    </StationForm>
  )
  return (
    <>
      <div className="grid gap-3">
        <Link to={`/o/${project.organization_id}/projects/${project.id}`} className="text-primary justify-self-start font-medium hover:underline">
          {project.name}
        </Link>
        <PageHeader title="Stations" intro="Sensors on site, what they measure and how far to trust them.">{canEdit && stations.length > 0 && add}</PageHeader>
      </div>
      {!chosen ? (
        <Empty title="No stations yet">
          <p>A station is a sensor and a small board with Wi-Fi, such as an SHT31 on an ESP32. Register it here to get its key.</p>
          {canEdit && <div className="text-foreground mt-3">{add}</div>}
        </Empty>
      ) : (
        <div className="grid items-start gap-8 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <div className="grid gap-4">
            <div className="h-52 overflow-hidden rounded-lg border">
              <Suspense fallback={null}>
                <StationMap plot={plot} selected={chosen.id} onSelect={choose}
                  pins={stations.map((s) => ({ id: s.id, name: s.name, at: [s.longitude, s.latitude], look: STATES[s.state].look }))} />
              </Suspense>
            </div>
            <ul className="bg-card divide-y rounded-lg border">
              {stations.map((s) => (
                <li key={s.id}>
                  <button type="button" aria-current={s.id === chosen.id} onClick={() => choose(s.id)}
                    className="hover:bg-accent/60 aria-[current=true]:bg-accent flex w-full items-center gap-3 px-4 py-2.5 text-left">
                    <span aria-hidden className={`size-2.5 shrink-0 rounded-full ${STATES[s.state].look}`} />
                    <span className="mr-auto grid min-w-0">
                      <span className="truncate font-medium">{s.name}</span>
                      <span className="text-muted-foreground text-sm">{s.problems.length > 0 ? "Needs attention" : STATES[s.state].label}</span>
                    </span>
                    {s.latest[0] && s.state === "online" && <span className="tabular-nums">{neat(s.latest[0].value)} {s.latest[0].unit}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <Detail key={chosen.id} project={project.id} station={chosen} canEdit={canEdit} plot={plot} middle={middle} onKey={setMade} />
        </div>
      )}
      {made && <KeyDialog made={made} onDone={() => setMade(null)} />}
    </>
  )
}

function Detail({ project, station, canEdit, plot, middle, onKey }: {
  project: string; station: Station; canEdit: boolean; plot: Polygon | null; middle: [number, number] | null; onKey: (made: Schemas["DeviceKeyOut"]) => void
}) { // prettier-ignore
  const path = { params: { path: { project_id: project, device_id: station.id } } }
  const retire = useAction(() => call(http.POST("/api/v1/projects/{project_id}/devices/{device_id}/retire", path)), "Station retired")
  const renew = useAction(async () => onKey(await call(http.POST("/api/v1/projects/{project_id}/devices/{device_id}/key", path))), "New key made")
  const retired = station.state === "retired"
  return (
    <section className="grid gap-6" aria-labelledby="station">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id="station" className="text-xl">{station.name}</h2>
          <p className="text-muted-foreground">
            {STATES[station.state].label}{station.last_seen_at && <>, last heard <time dateTime={station.last_seen_at} title={dateTime(station.last_seen_at)}>{timeAgo(station.last_seen_at)}</time></>}
          </p>
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            {!retired && <CalibrationForm project={project} station={station} />}
            <StationForm project={project} station={station} plot={plot} middle={middle}><Button variant="outline" size="sm">Edit</Button></StationForm>
            <ConfirmButton size="sm" confirm="Make a new key" onConfirm={() => renew.mutate()} disabled={renew.isPending} question={retired ? `Bring ${station.name} back?` : `Make a new key for ${station.name}?`}
              consequence={retired ? "You get a new key to put on the station." : "The old key stops working at once. The station can't send anything until you put the new key on it."}>
              {retired ? "Bring back" : "New key"}
            </ConfirmButton>
            {!retired && (
              <ConfirmButton size="sm" confirm="Retire station" onConfirm={() => retire.mutate()} disabled={retire.isPending} question={`Retire ${station.name}?`} consequence="Its key stops working. Everything it measured stays.">
                Retire
              </ConfirmButton>
            )}
          </div>
        )}
      </div>
      {station.problems.length > 0 && (
        <ul className="border-destructive/40 bg-card grid gap-1 rounded-lg border p-4">
          {station.problems.map((p) => <li key={p} className="flex gap-2"><TriangleAlert aria-hidden className="text-destructive mt-0.5 size-4 shrink-0" />{p}</li>)}
        </ul>
      )}
      {station.last_seen_at === null ? (
        <Empty title={`${station.name} hasn't sent anything yet`}>It appears here within a minute of its first reading. Readings are never filled in or estimated.</Empty>
      ) : (
        <>
          <div className="grid gap-2">
          <dl aria-label="Latest readings" className="flex flex-wrap gap-x-10 gap-y-3">
            {station.latest.map((l) => (
              <div key={l.variable} className="flex flex-col-reverse">
                <dt className="text-muted-foreground">{VARIABLES[l.variable].title}</dt>
                <dd className="text-2xl leading-tight font-semibold">{neat(l.value)} {l.unit}</dd>
              </div>
            ))}
          </dl>
          {station.latest[0] && <p className="text-muted-foreground text-sm">Measured {moment(station.latest[0].at, station.zone)}</p>}
          </div>
          <History project={project} station={station} />
        </>
      )}
      <About station={station} />
    </section>
  )
}

const PERIODS = [["24", "Last 24 hours"], ["168", "Last 7 days"], ["720", "Last 30 days"], ["8760", "Last 365 days"], ["dates", "Choose dates"]] as const
// What there is a comparable model of
const COMPARABLE = { outdoors: ["air_temperature", "relative_humidity", "solar_irradiance"], indoors: ["air_temperature", "relative_humidity"] }

function History({ project, station }: { project: string; station: Station }) {
  const { zone } = station
  const [variable, setVariable] = useState<Variable>(station.latest[0]?.variable ?? "air_temperature")
  const [length, setLength] = useState<string>("24")
  const [dates, setDates] = useState(() => ({ from: today(zone), to: today(zone) }))
  const [against, setAgainst] = useState("")
  const comparable = COMPARABLE[station.placement].includes(variable)
  const period: Period =
    length === "dates"
      ? { from: wallTime(dates.from, 0, zone).toISOString(), to: wallTime(dates.to, 24 * 60, zone).toISOString() }
      : { hours: Number(length) }
  const studies = useQuery({ ...queries.studies(project), enabled: station.placement === "indoors" })
  const rooms = studies.data?.items.filter((job) => job.engine === "energy" && job.status === "completed") ?? []
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <Choice label="Reading" value={variable} onChange={(v) => setVariable(v as Variable)}>
          {Object.entries(VARIABLES).map(([key, { title }]) => <NativeSelectOption key={key} value={key}>{title}</NativeSelectOption>)}
        </Choice>
        <Choice label="Period" value={length} onChange={setLength}>
          {PERIODS.map(([key, text]) => <NativeSelectOption key={key} value={key}>{text}</NativeSelectOption>)}
        </Choice>
        {length === "dates" && (["from", "to"] as const).map((end) => (
          <div key={end} className="grid gap-1">
            <Label htmlFor={`history-${end}`} className="text-muted-foreground font-normal">{end === "from" ? "From" : "To"}</Label>
            <Input id={`history-${end}`} type="date" className="bg-card" value={dates[end]} max={today(zone)} onChange={(e) => e.target.value && setDates({ ...dates, [end]: e.target.value })} />
          </div>
        ))}
        {comparable && (
          <Choice label="Compare with" value={against} onChange={setAgainst}>
            <NativeSelectOption value="">Nothing</NativeSelectOption>
            {station.placement === "outdoors" && <NativeSelectOption value="nasa">NASA's weather model</NativeSelectOption>}
            {station.placement === "indoors" && rooms.map((job) => (
              <NativeSelectOptGroup key={job.id} label={`${job.design_name}, version ${job.design_revision}, ${dateTime(job.created_at)}`}>
                {(job.summary.rooms as { room_id: string; name: string }[]).map((r) => <NativeSelectOption key={r.room_id} value={`${job.id}/${r.room_id}`}>{r.name}</NativeSelectOption>)}
              </NativeSelectOptGroup>
            ))}
          </Choice>
        )}
      </div>
      {comparable && against ? <Comparison project={project} station={station} variable={variable} period={period} against={against} /> : <Series project={project} station={station} variable={variable} period={period} />}
    </div>
  )
}

function Choice({ label, value, onChange, children }: { label: string; value: string; onChange: (value: string) => void; children: React.ReactNode }) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={`history-${label}`} className="text-muted-foreground font-normal">{label}</Label>
      <NativeSelect id={`history-${label}`} className="bg-card" value={value} onChange={(e) => onChange(e.target.value)}>{children}</NativeSelect>
    </div>
  )
}

type View = { project: string; station: Station; variable: Variable; period: Period }
const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`

function Series({ project, station, variable, period }: View) {
  const { title, unit } = VARIABLES[variable]
  return (
    <Loaded query={useQuery(queries.readings(project, station.id, variable, period))}>
      {(found) => {
        const points = found.points.map((p) => ({ at: Date.parse(p.at), value: p.mean, low: p.low, high: p.high }))
        const total = found.points.reduce((sum, p) => sum + p.count, 0)
        const average = found.points.reduce((sum, p) => sum + p.mean * p.count, 0) / total
        const file = `/api/v1/projects/${project}/devices/${station.id}/readings.csv?${new URLSearchParams({ start: found.start, end: found.end })}`
        return (
          <>
            {points.length === 0 ? <Empty title={`No readings of ${title.toLowerCase()} in this period`} /> : (
              <>
                <TimeChart label={`${title} over time`} unit={unit} zone={found.zone} step_s={found.bucket_s}
                  start={Date.parse(found.start)} end={Date.parse(found.end)} lines={[{ name: `${title}, measured`, color: MEASURED, points }]} />
                <dl aria-label="In this period" className="flex flex-wrap gap-x-10 gap-y-2">
                  {([["Lowest", Math.min(...points.map((p) => p.low))], ["Average", average], ["Highest", Math.max(...points.map((p) => p.high))]] as const).map(([name, value]) => (
                    <div key={name}><dt className="text-muted-foreground text-sm">{name}</dt><dd className="font-medium">{neat(value)} {unit}</dd></div>
                  ))}
                </dl>
              </>
            )}
            <div className="text-muted-foreground flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 text-sm">
              <p className="max-w-prose">
                {count(total, "reading")}{found.bucket_s > station.interval_s && `, averaged ${every(found.bucket_s)}. The band runs from the lowest to the highest`}.
                {found.left_out > 0 && ` ${count(found.left_out, "impossible reading is", "impossible readings are")} left out.`} Times are on the clock in {found.zone.split("/").at(-1)!.replaceAll("_", " ")}.
                {!station.calibrated_on && " This station has not been calibrated, so treat small differences with care."}
              </p>
              <a href={file} download className="text-primary font-medium hover:underline">Download CSV</a>
            </div>
          </>
        )
      }}
    </Loaded>
  )
}

function Comparison({ project, station, variable, period, against }: View & { against: string }) {
  const { title, unit } = VARIABLES[variable]
  return (
    <Loaded query={useQuery(queries.comparison(project, station.id, variable, period, against))}>
      {(found) => {
        const line = (key: "measured" | "modelled") => found.points.map((p) => ({ at: Date.parse(p.at), value: p[key] }))
        const lines: TimeLine[] = [
          { name: "Measured", color: MEASURED, points: line("measured") },
          { name: "Modelled", color: MODELLED, dashed: true, points: line("modelled") },
        ]
        const a = found.agreement
        return (
          <>
            {!a ? (
              <Empty title="No hours to compare">{against === "nasa" ? "NASA publishes with a delay of several days. Choose a longer period." : "The station and the simulation have no hours in common in this period."}</Empty>
            ) : (
              <>
                <TimeChart label={`${title}, measured and modelled`} unit={unit} zone={found.zone} step_s={3600} lines={lines}
                  start={Date.parse(found.points[0]!.at)} end={Date.parse(found.points.at(-1)!.at) + 3_600_000} />
                <p className="max-w-prose">
                  {a.bias === 0 ? "On average the model and the station agree." : `On average the model is ${Math.abs(a.bias)} ${unit} ${a.bias > 0 ? "higher" : "lower"} than the station.`} A single hour differs by {a.mean_absolute_error} {unit} on average, over {count(a.hours, "hour")}.
                </p>
                <p className="text-muted-foreground text-sm">Root mean square error {a.rmse} {unit}{a.r2 !== null && `, r² ${a.r2}`}. Both lines are averages over whole hours.</p>
              </>
            )}
            <ul className="text-muted-foreground grid max-w-prose gap-1 text-sm">
              <li>Model: {found.source}. {found.credit}</li>
              {found.notes.map((note) => <li key={note}>{note}</li>)}
            </ul>
          </>
        )
      }}
    </Loaded>
  )
}

function About({ station }: { station: Station }) {
  const corrections = Object.entries(station.offsets).map(([v, by]) => `${VARIABLES[v as Variable].title.toLowerCase()} ${by! > 0 ? "+" : ""}${by} ${VARIABLES[v as Variable].unit}`)
  const facts = [
    ["Position", coordinates([station.longitude, station.latitude])],
    ["Placed", `${station.placement === "indoors" ? "Indoors" : station.shielded ? "Outdoors, with a radiation shield" : "Outdoors, without a radiation shield"}, ${station.height_m} m up`],
    ["Measures", every(station.interval_s)],
    ["Sensor and board", station.hardware || "Not given"],
    ["Software", station.firmware || "Not reported"],
    ["Calibration", station.calibrated_on ? `${station.calibrated_on}, against ${station.calibration_note}. Correction: ${corrections.join(", ") || "none needed"}` : "Never. Its readings are not a scientific reference."],
  ] as const // prettier-ignore
  return (
    <section className="grid gap-3 border-t pt-5" aria-labelledby="about-station">
      <h3 id="about-station" className="font-semibold">About this station</h3>
      <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-[max-content_1fr]">
        {facts.map(([name, value]) => <div key={name} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="mb-1 break-words sm:mb-0">{value}</dd></div>)}
      </dl>
    </section>
  )
}
