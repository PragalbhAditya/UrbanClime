import { useMutation, useQuery } from "@tanstack/react-query"
import { ChevronLeft, History, Maximize, Redo2, Save, Sun, Undo2 } from "lucide-react"
import { lazy, Suspense, useEffect, useEffectEvent, useMemo, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router"
import { toast } from "sonner"
import { ErrorMessage, Loaded } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { dateTime } from "@/lib/format"
import { today } from "@/lib/sun"
import { ApiError, call, http, type Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { LibraryDialog } from "./library-dialog"
import { addBuilding, addOpening, addRoom, CantDo, duplicateBuilding, elevations, find, partition, remove, type Defaults } from "./model"
import { corners, crossesItself, toSite, type Scene } from "./plan"
import { Properties, type Edit } from "./properties"
import { hourIn, hourOf, outline, roomScale, scaleFor, VARIABLES, type Result } from "./results"
import { Legend } from "./simulations"
import { isLit, useStudio, useSun, type View } from "./store"
import { AnalysisPanel, Timeline } from "./sun-panel"
import { addObject, duplicateObject, findObject, siteKind } from "./site"
import { hintFor, Tools, TOOLS } from "./tools"

const Viewport = lazy(() => import("./viewport")) // three.js is large, so only this screen loads it

const VIEWS: [View, string][] = [["perspective", "3D"], ["orthographic", "3D, parallel"], ["plan", "Plan"]]

export function StudioPage() {
  const { projectId = "", designId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const design = useQuery({ ...queries.design(projectId, designId), staleTime: Infinity, refetchOnWindowFocus: false })
  return (
    <Loaded query={project}>
      {(p) => <Loaded query={design}>{(d) => <LoadLibrary project={p} design={d} key={d.id} />}</Loaded>}
    </Loaded>
  )
}

type Project = Schemas["ProjectDetailOut"]
type Design = Schemas["DesignDetailOut"]

function LoadLibrary({ project, design }: { project: Project; design: Design }) {
  const library = useQuery(queries.library(project.organization_id))
  return <Loaded query={library}>{(l) => <Studio project={project} design={design} library={l} />}</Loaded>
}

function Studio({ project, design, library }: { project: Project; design: Design; library: Schemas["LibraryOut"] }) {
  const canEdit = project.archived_at === null && design.archived_at === null && project.permissions.includes("edit")
  const [opened] = useState(design)
  const [search] = useSearchParams()
  const [pointedAt] = useState(() => (search.get("select") ?? "").split(",").filter((id) => find(design.scene, id) ?? findObject(design.scene, id)))
  const [ready, setReady] = useState(false)
  useEffect(() => {
    useStudio.getState().open(opened.scene, opened.revision)
    if (pointedAt.length > 0) useStudio.setState((s) => ({ selected: pointedAt, storeyId: find(opened.scene, pointedAt[0])?.storey?.id ?? s.storeyId }))
    useSun.setState(useSun.getInitialState(), true)
    setReady(true) // eslint-disable-line react-hooks/set-state-in-effect -- the store must hold this design before anything reads it
  }, [opened, pointedAt])

  const { scene, saved, past, future, tool, view, cutaway, section, revision, storeyId, set, undo, redo } = useStudio()
  const around = useQuery(queries.designSurroundings(project.id, design.id))
  const [frame, setFrame] = useState(0)
  const showEverything = () => {
    useSun.setState({ focus: null })
    setFrame((n) => n + 1)
  }
  const [panel, setPanel] = useState<"none" | "versions" | "materials">("none")
  const { on: analysing, shown, awaited, opacity, fitHour, hidden, day, minute } = useSun()
  const sunny = useSun(isLit)
  const [tab, setTab] = useState<"analysis" | "properties">("analysis")
  const zone = around.data?.time_zone ?? "UTC"
  const jobs = useQuery({ ...queries.simulations(project.id, design.id), enabled: analysing })
  const job = jobs.data?.items.find((j) => j.id === shown?.job)
  const maps = job?.summary.maps as { file: string }[] | undefined
  const file = useQuery({ ...queries.output(project.id, shown?.job ?? "", shown?.file ?? maps?.[0]?.file), enabled: !!shown && !!job })
  // Some results have a value for every hour, so they follow the time slider.
  const oneDay = file.data && !("rooms" in file.data) && file.data.period === "hour" ? file.data.frames : null
  const hour = !file.data ? 0 : "rooms" in file.data ? (day ? hourOf(file.data, day, minute) : 0) : oneDay ? hourIn(oneDay, minute) : 0
  const only = oneDay && fitHour ? hour : null
  const scale = useMemo(() => {
    if (!file.data) return undefined
    if ("rooms" in file.data) return roomScale(file.data)
    const { variable, surfaces } = file.data
    return scaleFor(variable, only === null ? surfaces : surfaces.map((g) => ({ ...g, values: [g.values[only]!] })))
  }, [file.data, only])
  const result = useMemo<Result | null>(() => {
    if (!analysing || !shown || !file.data || !scale) return null
    const { read } = VARIABLES[file.data.variable]!
    // Rooms are looked at one storey at a time, because the storeys above are lifted off.
    const rooms = scene.buildings.flatMap((b) => b.storeys).find((s) => s.id === storeyId)?.rooms.map((r) => r.id)
    if ("rooms" in file.data) {
      const here = file.data.rooms.filter((r) => rooms?.includes(r.id))
      return { grids: [], frame: hour, rooms: here.map(({ id, name, values }) => ({ id, name, value: values[hour]! })), scale, opacity, read }
    }
    const grids = file.data.surfaces.filter((g) => (g.kind === "workplane" ? rooms?.includes(g.object_id!) : !hidden.includes(g.kind)))
    const frame = file.data.period === "hour" ? hour : Math.min(shown.frame, file.data.frames.length - 1)
    return { grids, frame, rooms: [], scale, opacity, read }
  }, [analysing, shown, file.data, scale, hour, opacity, hidden, scene.buildings, storeyId])
  const finished = jobs.data?.items.some((j) => j.id === awaited && j.status === "completed")
  useEffect(() => {
    if (finished) useSun.setState({ shown: { job: awaited!, frame: 0 }, awaited: null })
  }, [finished, awaited])
  // A result inside rooms opens the building at their storey.
  const showing = analysing && !!shown
  const indoors = useMemo(() => {
    if (!showing || !file.data) return []
    if (!("rooms" in file.data)) return file.data.surfaces.filter((g) => g.kind === "workplane").map((g) => ({ object_id: g.object_id!, points: outline(g), z: g.origin[2]! }))
    const { scene } = useStudio.getState()
    return file.data.rooms.flatMap(({ id }) => {
      const { building, storey, room } = find(scene, id) ?? {}
      return building && storey && room ? [{ object_id: id, points: corners(room).map((p) => toSite(building, p)), z: elevations(building).get(storey.id)! }] : []
    })
  }, [showing, file.data])
  const wholeHouse = !!file.data && "rooms" in file.data
  // The sun and shadows on screen are those of the day in the result.
  const itsDay = showing ? oneDay?.[0]!.slice(5, 10) : undefined
  useEffect(() => {
    if (itsDay) useSun.setState((s) => ({ day: `${s.day.slice(0, 4)}-${itsDay}` }))
  }, [itsDay, shown?.job])
  const firstRoom = indoors[0]?.object_id
  useEffect(() => {
    useSun.setState({ inside: indoors.length > 0, focus: indoors.length > 0 ? indoors : null })
  }, [indoors])
  useEffect(() => {
    const { storeyId, set, scene } = useStudio.getState()
    const place = find(scene, firstRoom)
    if (place?.storey && place.storey.id !== storeyId && !(wholeHouse && storeyId)) set({ storeyId: place.storey.id, selected: [] })
  }, [firstRoom, wholeHouse])
  const pointer = useRef<HTMLOutputElement>(null)
  const compass = useRef<HTMLDivElement>(null)
  // These run on every mouse move and camera turn, so they write to the page directly instead of re-rendering it.
  const [{ showPointer, turnCompass }] = useState(() => ({
    showPointer: (text: string) => void (pointer.current && (pointer.current.textContent = text)),
    turnCompass: (radians: number) => void (compass.current && (compass.current.style.transform = `rotate(${radians}rad)`)),
  }))
  const dirty = ready && scene !== saved
  const defaults = library.defaults as Defaults

  const edit: Edit = (change) => {
    try {
      return useStudio.getState().change(change)
    } catch (error) {
      say(error)
    }
  }
  const say = (error: unknown) => {
    if (!(error instanceof CantDo)) throw error
    toast.error(error.message)
  }

  const save = useMutation({
    mutationFn: (sent: Scene) =>
      call(
        http.PUT("/api/v1/projects/{project_id}/designs/{design_id}", {
          params: { path: { project_id: project.id, design_id: design.id } },
          body: { scene: sent, base_revision: useStudio.getState().revision, note: "" },
        }),
      ),
    onSuccess: (made, sent) => {
      useStudio.getState().markSaved(sent, made.revision)
      toast.success(`Saved as version ${made.revision}`)
    },
  })

  const onKey = useEffectEvent((event: KeyboardEvent) => {
    const typing = (event.target as HTMLElement).closest("input, select, textarea, [role=dialog]")
    const key = event.key.toLowerCase()
    if (event.metaKey || event.ctrlKey) {
      if (key === "s") {
        event.preventDefault()
        if (canEdit && dirty && !save.isPending) save.mutate(scene)
      } else if (!typing && canEdit && key === "z") {
        event.preventDefault()
        if (event.shiftKey) redo()
        else undo()
      } else if (!typing && canEdit && key === "d") {
        event.preventDefault()
        const id = useStudio.getState().selected[0]
        const building = find(scene, id)?.building
        const object = findObject(scene, id)
        const made = object ? edit((s) => duplicateObject(s, object.id)) : building && edit((s) => duplicateBuilding(s, building.id))
        if (made) set({ selected: [made] })
      }
      return
    }
    if (typing || event.altKey) return
    if (key === "escape") {
      if (tool !== "select") set({ tool: "select" })
      else {
        const place = find(scene, useStudio.getState().selected[0])
        const parent = place?.opening ? place.wall : place?.wall ? place.room : place?.room || place?.storey ? place.building : null
        set({ selected: parent ? [parent.id] : [] })
      }
    } else if ((key === "delete" || key === "backspace") && canEdit) {
      const { selected } = useStudio.getState()
      if (selected.length && edit((s) => (selected.forEach((id) => (find(s, id) || findObject(s, id)) && remove(s, id)), true))) set({ selected: [] })
    } else if (key === "f") showEverything()
    else if (["1", "2", "3"].includes(key)) set({ view: VIEWS[Number(key) - 1]![0] })
    else if (canEdit) {
      if (key === "t") set({ tool: "tree" })
      const wanted = TOOLS.find((t) => t.key === key)
      if (wanted && (!wanted.inside || useStudio.getState().storeyId)) set({ tool: wanted.tool })
    }
  })
  useEffect(() => {
    const listen = (event: KeyboardEvent) => onKey(event)
    window.addEventListener("keydown", listen)
    return () => window.removeEventListener("keydown", listen)
  }, [])
  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [dirty])

  const actions = useMemo(
    () => ({
      say,
      draw: (kind: typeof tool, points: [number, number][]) => {
        const { storeyId } = useStudio.getState()
        const site = siteKind(kind)
        if (site) {
          const made = edit((s) => {
            if (site.shape === "area" && crossesItself(points)) throw new CantDo("The outline crosses itself. Draw it again.")
            return addObject(s, site.kind, points, library.surfaces)
          })
          if (made) set({ selected: [made], tool: kind === "tree" ? kind : "select" }) // trees usually come in rows
          return
        }
        const made = edit((s) => {
          if (kind !== "partition" && crossesItself(points)) throw new CantDo("The outline crosses itself. Draw it again.")
          if (kind === "partition") return partition(s, storeyId!, points[0]!, points[1]!, defaults)
          return kind === "room" ? addRoom(s, storeyId!, points, defaults) : addBuilding(s, points, defaults)
        })
        const place = find(useStudio.getState().scene, made)
        if (place) set({ selected: [made!], tool: kind === "partition" ? kind : "select", storeyId: place.storey?.id ?? place.building.storeys[0]!.id })
      },
      place: (wallId: string, at: number) => {
        const kind = useStudio.getState().tool as "window" | "door"
        const made = edit((s) => addOpening(s, wallId, at, kind, defaults))
        if (made) set({ selected: [made] })
      },
    }),
    [defaults, library], // eslint-disable-line react-hooks/exhaustive-deps -- edit and set never change what they do
  )

  if (!ready) return null
  const conflict = save.error instanceof ApiError && save.error.status === 409

  return (
    <div className="grid h-dvh grid-rows-[auto_1fr_auto_auto]">
      <header className="bg-card flex flex-wrap items-center gap-x-2 gap-y-2 border-b px-3 py-2">
        <Link to={`/o/${project.organization_id}/projects/${project.id}`} className="text-primary flex min-w-0 items-center gap-1 rounded-md font-medium hover:underline">
          <ChevronLeft aria-hidden className="size-4 shrink-0" />
          <span className="max-w-40 truncate">{project.name}</span>
        </Link>
        <h1 className="mr-auto min-w-0 truncate px-2 text-lg">{design.name}</h1>
        <div role="group" aria-label="View" className="flex rounded-md border p-0.5">
          {VIEWS.map(([v, label], i) => (
            <button key={v} type="button" aria-pressed={view === v} title={`${label} (${i + 1})`} onClick={() => set({ view: v })}
              className="aria-pressed:bg-primary aria-pressed:text-primary-foreground rounded-sm px-2.5 py-1 text-sm">
              {label}
            </button>
          ))}
        </div>
        <Button variant="ghost" size="sm" aria-pressed={analysing} className="aria-pressed:bg-secondary" disabled={!around.data}
          onClick={() => useSun.setState((s) => ({ on: !s.on, playing: false, day: s.day || today(zone) }))}>
          <Sun aria-hidden /> Analyse
        </Button>
        <Button variant="ghost" size="icon" aria-label="Show everything" title="Show everything (F)" onClick={showEverything}><Maximize aria-hidden /></Button>
        {canEdit && (
          <>
            <Button variant="ghost" size="icon" aria-label="Undo" title="Undo (Ctrl or ⌘ Z)" disabled={!past.length} onClick={undo}><Undo2 aria-hidden /></Button>
            <Button variant="ghost" size="icon" aria-label="Redo" title="Redo (Shift Ctrl or ⌘ Z)" disabled={!future.length} onClick={redo}><Redo2 aria-hidden /></Button>
          </>
        )}
        <Button variant="ghost" size="sm" aria-expanded={panel === "versions"} onClick={() => setPanel(panel === "versions" ? "none" : "versions")}>
          <History aria-hidden /> Version {revision}
        </Button>
        {canEdit && (
          <Button size="sm" disabled={!dirty || save.isPending} onClick={() => save.mutate(scene)}>
            <Save aria-hidden /> {save.isPending ? "Saving" : dirty ? "Save design" : "Saved"}
          </Button>
        )}
      </header>

      <div className="grid min-h-0 grid-rows-[50dvh_auto_auto] overflow-y-auto lg:grid-cols-[15rem_1fr_18rem] lg:grid-rows-1 lg:overflow-hidden">
        <aside aria-label="Design tools" className="bg-card order-2 border-b p-3 lg:order-none lg:overflow-y-auto lg:border-r lg:border-b-0">
          <Tools edit={edit} library={library} canEdit={canEdit} />
        </aside>
        <main id="content" className="relative min-h-0 min-w-0">
          <Suspense fallback={<p className="text-muted-foreground p-6">Loading the 3D view</p>}>
            {!around.isPending && (
              <Viewport library={library} around={around.data} canEdit={canEdit} actions={actions} onPointer={showPointer} onTurn={turnCompass} frame={frame} result={result} />
            )}
          </Suspense>
          <div className="bg-card/90 absolute top-3 left-3 grid gap-1.5 rounded-md border px-3 py-2 text-sm">
            {!analysing && <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-primary" checked={cutaway} onChange={(e) => set({ cutaway: e.target.checked })} />
              Look inside this storey
            </label>}
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-primary" checked={section !== null} onChange={(e) => set({ section: e.target.checked ? 0 : null })} />
              Cut through
            </label>
            {section !== null && (
              <input type="range" aria-label="Where to cut, metres north" min={-60} max={60} step={0.5} value={section} onChange={(e) => set({ section: Number(e.target.value) })} />
            )}
          </div>
          <div ref={compass} role="img" aria-label="North arrow" className="absolute top-3 right-3 grid size-11 place-items-center rounded-full border bg-white/90">
            <svg viewBox="0 0 40 40" className="size-9" aria-hidden>
              <path d="M20 4 L26 21 H14 Z" fill="#17262b" />
              <path d="M20 36 L26 21 H14 Z" fill="none" stroke="#17262b" />
              <text x="20" y="19" textAnchor="middle" fontSize="9" fontWeight="700" fill="#fff">N</text>
            </svg>
          </div>
          {result && job && file.data && <Legend job={job} file={file.data} result={result} stale={dirty || job.design_revision !== revision} />}
          {save.error && (
            <div className="absolute inset-x-3 bottom-3 max-w-lg">
              <ErrorMessage error={save.error} />
              {conflict && <p className="bg-card mt-1 rounded-md border p-2 text-sm">Your changes are still here. Reload to see the newer version; copy this design first if you want to keep both.</p>}
            </div>
          )}
        </main>
        <aside aria-label="Properties" className="bg-card order-3 p-4 lg:order-none lg:overflow-y-auto lg:border-l">
          {analysing && panel !== "versions" && (
            <div role="group" aria-label="Panel" className="mb-4 flex rounded-md border p-0.5">
              {(["analysis", "properties"] as const).map((t) => (
                <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground flex-1 rounded-sm px-2.5 py-1 text-sm">
                  {t === "analysis" ? "Analysis" : "Properties"}
                </button>
              ))}
            </div>
          )}
          {panel === "versions" ? (
            <Versions projectId={project.id} designId={design.id} canEdit={canEdit} onClose={() => setPanel("none")} />
          ) : analysing && tab === "analysis" ? (
            <AnalysisPanel project={project.id} design={design.id} zone={zone} canRun={project.archived_at === null && design.archived_at === null && project.permissions.includes("simulate")}
              dirty={dirty && canEdit} save={() => save.mutateAsync(scene)} jobs={jobs.data?.items} engines={jobs.data?.engines} hours={library.hours} />
          ) : (
            <Properties library={library} edit={edit} canEdit={canEdit} onMaterials={() => setPanel("materials")} />
          )}
        </aside>
      </div>

      {(sunny || (result && wholeHouse)) && <Timeline zone={zone} night={wholeHouse || !!oneDay} />}
      <footer className="bg-card text-muted-foreground flex flex-wrap justify-between gap-x-6 border-t px-3 py-1.5 text-sm">
        <span role="status">{hintFor(tool)}</span>
        <output ref={pointer} className="tabular-nums" />
      </footer>
      <LibraryDialog organizationId={project.organization_id} library={library} canAdd={canEdit && project.permissions.includes("create")} open={panel === "materials"} onClose={() => setPanel("none")} />
    </div>
  )
}

function Versions({ projectId, designId, canEdit, onClose }: { projectId: string; designId: string; canEdit: boolean; onClose: () => void }) {
  const list = useQuery(queries.designRevisions(projectId, designId))
  const current = useStudio((s) => s.revision)
  const open = useMutation({
    mutationFn: (revision: number) =>
      call(http.GET("/api/v1/projects/{project_id}/designs/{design_id}/revisions/{revision}", { params: { path: { project_id: projectId, design_id: designId, revision } } })) as Promise<Design>,
    onSuccess: (old) => {
      useStudio.getState().replace(old.scene)
      useStudio.getState().set({ selected: [], storeyId: old.scene.buildings[0]?.storeys[0]?.id ?? null })
      toast.success(`Showing version ${old.revision}. Save to keep it, or undo.`)
    },
    onError: (error) => toast.error(error.message),
  })
  return (
    <section aria-labelledby="versions" className="grid gap-3">
      <div className="flex items-center justify-between">
        <h2 id="versions">Versions</h2>
        <Button variant="ghost" size="sm" onClick={onClose}>Close</Button>
      </div>
      <p className="text-muted-foreground">Every save is kept. Opening an old version never erases a newer one.</p>
      <Loaded query={list}>
        {({ items }) => (
          <ol className="divide-y">
            {items.map((r) => (
              <li key={r.revision} className="flex items-center justify-between gap-2 py-2">
                <span className="grid">
                  <span className="font-medium">Version {r.revision}</span>
                  <span className="text-muted-foreground text-sm">{dateTime(r.created_at)}{r.saved_by && ` by ${r.saved_by}`}</span>
                </span>
                {canEdit && r.revision !== current && <Button variant="outline" size="sm" disabled={open.isPending} onClick={() => open.mutate(r.revision)}>Open</Button>}
              </li>
            ))}
          </ol>
        )}
      </Loaded>
    </section>
  )
}
