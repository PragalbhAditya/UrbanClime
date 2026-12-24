import { useMutation, useQuery } from "@tanstack/react-query"
import { ChevronLeft, Search } from "lucide-react"
import { lazy, Suspense, useEffect, useState } from "react"
import { Link, useParams } from "react-router"
import { toast } from "sonner"
import { ErrorMessage, Loaded } from "@/components/feedback"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import type { Polygon } from "@/lib/geojson"
import { AREA_UNITS, areaUnit, coordinates, parseCoordinates, rememberAreaUnit, type AreaUnit } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { KINDS, middle, type Feature, type Kind } from "./kinds"
import { PlotPanel, type Draft } from "./plot-panel"
import type { Tool, View } from "./site-map"
import { FeatureDetails, SurroundingsPanel } from "./surroundings-panel"

const SiteMap = lazy(() => import("./site-map")) // the map library is large, so only this screen loads it
const PATNA: [number, number] = [85.1376, 25.5941]

export function MapPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  const site = useQuery(queries.site(projectId))
  return (
    <Loaded query={project}>
      {(p) => <Loaded query={site}>{(s) => <Workspace project={p} site={s} key={p.id} />}</Loaded>}
    </Loaded>
  )
}

function useUnit() {
  const [unit, setUnit] = useState(areaUnit)
  const change = (next: AreaUnit) => {
    rememberAreaUnit(next)
    setUnit(next)
  }
  return [unit, change] as const
}

type WorkspaceProps = { project: Schemas["ProjectDetailOut"]; site: Schemas["SiteOut"] | null }

function Workspace({ project, site }: WorkspaceProps) {
  const project_id = project.id
  const canEdit = project.archived_at === null && project.permissions.includes("edit")
  const saved = (site?.boundary as Polygon | undefined) ?? null
  const features = useQuery(queries.siteFeatures(project_id)).data?.items
  const config = useQuery(queries.mapConfig())

  const [unit, setUnit] = useUnit()
  const [tool, setTool] = useState<Tool>({ type: "none" })
  const [adding, setAdding] = useState<Kind | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [view, setView] = useState<View>(() => (saved ? { fit: saved } : { center: PATNA, zoom: 12 }))
  const [hidden, setHidden] = useState<ReadonlySet<Kind>>(new Set())
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [pointer, setPointer] = useState<[number, number] | null>(null)
  const [center, setCenter] = useState<[number, number]>(PATNA)
  const [terrain, setTerrain] = useState(false)
  const [satellite, setSatellite] = useState(false)
  const [trouble, setTrouble] = useState(false)

  const measured = useQuery(queries.measurements(draft?.boundary ?? null))
  const selected = features?.find((f) => f.id === selectedId)

  const save = useMutation({
    mutationFn: ({ boundary, origin }: Draft) =>
      call(
        http.PUT("/api/v1/projects/{project_id}/site", {
          params: { path: { project_id } },
          body: { boundary, origin, base_revision: site?.revision ?? 0 },
        }),
      ),
    onSuccess: () => {
      toast.success("Plot saved")
      stop()
    },
  })
  const add = useMutation({
    mutationFn: (body: Schemas["FeatureIn"]) =>
      call(http.POST("/api/v1/projects/{project_id}/site/features", { params: { path: { project_id } }, body })),
    onSuccess: (made) => setSelectedId(made.id),
    onError: (error) => toast.error(error.message),
  })

  const stop = () => {
    setTool({ type: "none" })
    setAdding(null)
    setDraft(null)
    save.reset()
  }
  const propose = (next: Draft) => {
    save.reset()
    setSelectedId(null)
    setDraft(next)
    setView({ fit: next.boundary })
    setTool({ type: next.boundary.coordinates.length === 1 ? "edit" : "none" })
  }

  const unsaved = draft !== null
  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [unsaved])

  return (
    <div className="grid h-dvh grid-rows-[auto_1fr]">
      <header className="bg-card flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 py-2.5">
        <Link
          to={`/o/${project.organization_id}/projects/${project_id}`}
          className="text-primary flex min-w-0 items-center gap-1 rounded-md font-medium hover:underline"
        >
          <ChevronLeft aria-hidden className="size-4 shrink-0" />
          <span className="truncate">{project.name}</span>
        </Link>
        <h1 className="mr-auto text-lg">Site map</h1>
        <NativeSelect aria-label="Units" value={unit} onChange={(e) => setUnit(e.target.value as AreaUnit)}>
          {Object.entries(AREA_UNITS).map(([key, { label }]) => (
            <NativeSelectOption key={key} value={key}>
              {label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </header>

      <div className="grid min-h-0 grid-rows-[45dvh_1fr] md:grid-cols-[22rem_1fr] md:grid-rows-1">
        <main id="content" className="bg-card order-last grid min-h-0 content-start gap-5 overflow-y-auto border-r p-4 md:order-none">
          <FindPlace onGo={(place) => setView({ center: place, zoom: 17 })} />
          {selected ? (
            <FeatureDetails
              key={selected.id}
              projectId={project_id}
              feature={selected}
              canEdit={canEdit}
              onClose={() => setSelectedId(null)}
            />
          ) : (
            <>
              <PlotPanel
                site={site}
                draft={draft}
                measurements={draft ? measured.data : site?.measurements}
                problem={save.error ?? (draft ? measured.error : null)}
                unit={unit}
                canEdit={canEdit}
                drawing={tool.type === "draw"}
                center={center}
                onDraw={() => {
                  stop()
                  setTool({ type: "draw" })
                }}
                onEdit={() => saved && propose({ boundary: saved, origin: site!.origin })}
                onCancel={stop}
                onDraft={propose}
                onSave={() => draft && save.mutate(draft)}
                saving={save.isPending}
              />
              {site && !draft && tool.type !== "draw" && features && (
                <SurroundingsPanel
                  projectId={project_id}
                  features={features}
                  hidden={hidden}
                  onToggle={(kind) =>
                    setHidden((now) => {
                      const next = new Set(now)
                      if (!next.delete(kind)) next.add(kind)
                      return next
                    })
                  }
                  canEdit={canEdit}
                  adding={adding}
                  onAdd={(kind) => {
                    setAdding(kind)
                    setTool(kind ? { type: "add", shape: KINDS[kind].draw } : { type: "none" })
                  }}
                  // Zoom out far enough to see what was just added.
                  onBrought={(radius) => setView({ center: site.measurements.center as [number, number], zoom: 18 - Math.log2(radius / 60) })}
                  onSelect={(feature: Feature) => {
                    setSelectedId(feature.id)
                    setView({ center: middle(feature.geometry), zoom: 18 })
                  }}
                />
              )}
            </>
          )}
        </main>

        <div className="relative min-h-0">
          <Suspense fallback={<p className="text-muted-foreground p-6">Loading the map</p>}>
            {config.isPending ? null : (
              <SiteMap
                plot={draft?.boundary ?? (tool.type === "draw" ? null : saved)}
                onPlot={(boundary) => {
                  setDraft({ boundary, origin: "drawn" })
                  setTool({ type: "edit" })
                }}
                tool={tool}
                onShape={(geometry) => {
                  if (adding) add.mutate({ kind: adding, geometry: geometry as never, name: "" })
                  setAdding(null)
                  setTool({ type: "none" })
                }}
                features={features ?? []}
                hidden={hidden}
                selected={selectedId}
                onSelect={setSelectedId}
                view={view}
                onPointer={setPointer}
                onCenter={setCenter}
                terrain={terrain}
                satellite={
                  config.data?.imagery_tiles_url
                    ? { tiles: config.data.imagery_tiles_url, attribution: config.data.imagery_attribution, visible: satellite }
                    : null
                }
                onTrouble={() => setTrouble(true)}
              />
            )}
          </Suspense>
          {trouble && (
            <Alert variant="destructive" className="absolute inset-x-4 top-4 w-auto max-w-md">
              <AlertDescription>The street map can't be reached. Your saved plot is safe. Reload to try again.</AlertDescription>
            </Alert>
          )}
          <div className="bg-card absolute top-3 left-3 grid gap-1.5 rounded-md border px-3 py-2 text-sm">
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-primary" checked={terrain} onChange={(e) => setTerrain(e.target.checked)} />
              Terrain
            </label>
            {config.data?.imagery_tiles_url && (
              <label className="flex items-center gap-2">
                <input type="checkbox" className="accent-primary" checked={satellite} onChange={(e) => setSatellite(e.target.checked)} />
                Satellite
              </label>
            )}
          </div>
          <output className="bg-card absolute bottom-3 left-3 rounded-md border px-2.5 py-1 text-sm tabular-nums">
            {coordinates(pointer ?? center)}
          </output>
        </div>
      </div>
    </div>
  )
}

function FindPlace({ onGo }: { onGo: (place: [number, number]) => void }) {
  const [text, setText] = useState("")
  const search = useMutation({
    mutationFn: (q: string) => call(http.GET("/api/v1/geo/search", { params: { query: { q } } })),
  })
  return (
    <form
      role="search"
      className="grid gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        const typed = parseCoordinates(text)
        if (typed) {
          search.reset()
          onGo(typed)
        } else if (text.trim().length > 1) search.mutate(text)
      }}
    >
      <div className="flex gap-2">
        <Input
          aria-label="Find a place or coordinates"
          placeholder="Place, or 25.617, 85.143"
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={200}
        />
        <Button type="submit" variant="outline" size="icon" aria-label="Search" disabled={search.isPending}>
          <Search aria-hidden />
        </Button>
      </div>
      <ErrorMessage error={search.error} />
      {search.data && (
        <ul className="divide-y rounded-md border" aria-label="Places found">
          {search.data.items.length === 0 && <li className="p-3">No place found. Try coordinates instead.</li>}
          {search.data.items.map((place, index) => (
            <li key={index}>
              <button
                type="button"
                className="hover:bg-accent grid w-full px-3 py-2 text-left"
                onClick={() => {
                  search.reset()
                  onGo([place.longitude, place.latitude])
                }}
              >
                <span className="font-medium">{place.name}</span>
                <span className="text-muted-foreground text-sm">{place.detail}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  )
}
