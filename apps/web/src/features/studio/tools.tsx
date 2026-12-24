import { AppWindow, DoorOpen, MousePointer2, PencilRuler, Square, SquareSplitHorizontal, Warehouse, type LucideIcon } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "cn"
import { area } from "@/lib/units"
import type { Schemas } from "@/services/api"
import type { Edit } from "./properties"
import { NumberField } from "./fields"
import { addBuilding, addRoom, addStorey, find, rectangleBetween, type Defaults } from "./model"
import { corners, type XY } from "./plan"
import { addObject, findObject, groundArea, SITE_KINDS, siteKind, startingPoints } from "./site"
import { useStudio, type Tool } from "./store"
import { useState } from "react"

export const TREE_COLOR = "#5f8f5a"

export const TOOLS: { tool: Tool; key: string; label: string; icon: LucideIcon; hint: string; inside: boolean }[] = [
  { tool: "select", key: "v", label: "Select", icon: MousePointer2, inside: false, hint: "Click a building, then its parts. Hold Shift to select several." },
  { tool: "building", key: "b", label: "Building", icon: Warehouse, inside: false, hint: "Click two opposite corners of the building." },
  { tool: "outline", key: "o", label: "Outline", icon: PencilRuler, inside: false, hint: "Click each corner of the building. Click the first one again, or press Enter, to finish." },
  { tool: "room", key: "r", label: "Room", icon: Square, inside: true, hint: "Click two opposite corners of the new room." },
  { tool: "partition", key: "p", label: "Partition", icon: SquareSplitHorizontal, inside: true, hint: "Click both ends of a wall across a room to divide it." },
  { tool: "window", key: "w", label: "Window", icon: AppWindow, inside: true, hint: "Click a wall where the window goes." },
  { tool: "door", key: "d", label: "Door", icon: DoorOpen, inside: true, hint: "Click a wall where the door goes." },
]

const HOW: Record<string, string> = {
  area: "Click each corner. Click the first one again, or press Enter, to finish.",
  strip: "Click each point along its middle. Click the last one again, or press Enter, to finish.",
  tree: "Click where each tree stands. Press Escape when you are done.",
  block: "Click where its middle goes.",
}
export const hintFor = (tool: Tool) => TOOLS.find((t) => t.tool === tool)?.hint ?? HOW[siteKind(tool)!.shape]!

type Props = { edit: Edit; library: Schemas["LibraryOut"]; canEdit: boolean }

export function Tools(props: Props) {
  const { tool, selected, scene } = useStudio()
  const [tab, setTab] = useState<"building" | "site">("building")
  const [last, setLast] = useState({ tool, selected })
  if (last.tool !== tool || last.selected !== selected) {
    // Follow what the person is doing, so the list they need is in front of them.
    setLast({ tool, selected })
    if (siteKind(tool) || findObject(scene, selected[0])) setTab("site")
    else if (tool !== "select" || find(scene, selected[0])) setTab("building")
  }
  return (
    <div className="grid content-start gap-4">
      <div role="group" aria-label="What to work on" className="grid grid-cols-2 rounded-md border p-0.5">
        {(["building", "site"] as const).map((t) => (
          <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)}
            className="aria-pressed:bg-primary aria-pressed:text-primary-foreground rounded-sm px-2 py-1">
            {t === "building" ? "Buildings" : "Site"}
          </button>
        ))}
      </div>
      {tab === "building" ? <BuildingTools {...props} /> : <SiteTools {...props} />}
    </div>
  )
}

function SiteTools({ edit, library, canEdit }: Props) {
  const { tool, scene, selected, set } = useStudio()
  const colors = new Map(library.materials.map((m) => [m.id, m.color]))
  const chosen = siteKind(tool)
  return (
    <>
      {canEdit && (["Ground", "Lines", "Things"] as const).map((group) => (
        <section key={group} aria-label={group} className="grid grid-cols-2 gap-1.5">
          <h2 className="col-span-2 text-base">{{ Ground: "Ground", Lines: "Roads, paths and walls", Things: "Trees and structures" }[group]}</h2>
          {SITE_KINDS.filter((k) => k.group === group).map(({ kind, label }) => (
            <button key={kind} type="button" aria-pressed={tool === kind} onClick={() => set({ tool: tool === kind ? "select" : kind })}
              className={cn("hover:bg-accent flex items-center gap-2 rounded-md border px-2 py-1.5 text-left text-sm leading-tight", tool === kind && "border-primary bg-accent font-medium")}>
              <span aria-hidden className={cn("size-3 shrink-0 border", kind === "tree" ? "rounded-full" : "rounded-xs")} style={{ background: kind === "tree" ? TREE_COLOR : colors.get(library.surfaces[kind]!) }} />
              {label}
            </button>
          ))}
        </section>
      ))}
      {canEdit && chosen && (
        <Button variant="outline" size="sm" onClick={() => {
          const made = edit((s) => addObject(s, chosen.kind, startingPoints(chosen.kind), library.surfaces))
          if (made) set({ selected: [made], tool: "select" })
        }}>
          Add one in the middle
        </Button>
      )}
      {scene.objects.length > 0 && (
        <section aria-labelledby="on-site" className="grid gap-1 border-t pt-3">
          <h2 id="on-site" className="mb-1 text-base">On this site</h2>
          {scene.objects.map((object) => (
            <button key={object.id} type="button" aria-pressed={selected.includes(object.id)} onClick={() => set({ selected: [object.id], tool: "select" })}
              className="hover:bg-accent aria-pressed:bg-accent flex justify-between gap-2 rounded-sm px-2 py-1 text-left">
              <span className="truncate">{object.name}</span>
              <span className="text-muted-foreground shrink-0 tabular-nums">{object.shape === "tree" ? `${object.height_m.toFixed(1)} m` : area(groundArea(object), "m2")}</span>
            </button>
          ))}
        </section>
      )}
    </>
  )
}

function BuildingTools({ edit, library, canEdit }: Props) {
  const { tool, scene, storeyId, set } = useStudio()
  const place = find(scene, storeyId ?? undefined)
  const { defaults } = library
  return (
    <>
      {canEdit && (
        <section aria-label="Tools" className="grid grid-cols-2 gap-1.5">
          {TOOLS.map(({ tool: t, key, label, icon: Icon, inside }) => (
            <button
              key={t}
              type="button"
              aria-pressed={tool === t}
              disabled={inside && !place}
              title={`${label} (${key.toUpperCase()})`}
              onClick={() => set({ tool: t, ...(inside && t !== "window" && t !== "door" ? { cutaway: true } : {}) })}
              className={cn(
                "hover:bg-accent flex items-center gap-2 rounded-md border px-2.5 py-2 text-left disabled:opacity-45",
                tool === t && "border-primary bg-accent text-accent-foreground font-medium",
              )}
            >
              <Icon aria-hidden className="size-4 shrink-0" />
              {label}
            </button>
          ))}
        </section>
      )}
      {canEdit && <BySize edit={edit} defaults={defaults} />}
      <Storeys edit={edit} canEdit={canEdit} />
    </>
  )
}

/** The same as drawing, for exact sizes and for people who don't use a mouse. */
function BySize({ edit, defaults }: { edit: Edit; defaults: Defaults }) {
  const { scene, storeyId, set } = useStudio()
  const [length, setLength] = useState(10)
  const [width, setWidth] = useState(8)
  const place = find(scene, storeyId ?? undefined)
  const add = (what: "building" | "room") => {
    if (what === "building") {
      const from = scene.buildings.length * (length + 3)
      const at: XY = [from - length / 2, -width / 2] // a design's origin is the middle of its plot
      const made = edit((s) => addBuilding(s, rectangleBetween(at, [at[0] + length, at[1] + width]), defaults))
      const building = made && find(useStudio.getState().scene, made)?.building
      if (building) set({ selected: [building.id], storeyId: building.storeys[0]!.id })
    } else {
      const taken = place!.storey!.rooms.flatMap(corners)
      const at: XY = taken.length ? [Math.max(...taken.map((p) => p[0])), Math.min(...taken.map((p) => p[1]))] : [0, 0]
      const made = edit((s) => addRoom(s, storeyId!, rectangleBetween(at, [at[0] + length, at[1] + width]), defaults))
      if (made) set({ selected: [made] })
    }
  }
  return (
    <details className="border-t pt-3">
      <summary className="cursor-pointer font-medium">Add by size</summary>
      <div className="mt-3 grid grid-cols-2 gap-3">
        <NumberField label="Length" unit="m" value={length} min={1} max={500} onCommit={setLength} />
        <NumberField label="Width" unit="m" value={width} min={1} max={500} onCommit={setWidth} />
        <Button variant="outline" size="sm" onClick={() => add("building")}>
          Add building
        </Button>
        <Button variant="outline" size="sm" disabled={!place} onClick={() => add("room")}>
          Add room
        </Button>
      </div>
    </details>
  )
}

function Storeys({ edit, canEdit }: { edit: Edit; canEdit: boolean }) {
  const { scene, storeyId, selected, set } = useStudio()
  if (scene.buildings.length === 0) return null
  return (
    <section aria-labelledby="storeys" className="grid gap-3 border-t pt-3">
      <h2 id="storeys">Buildings and storeys</h2>
      {scene.buildings.map((building) => (
        <div key={building.id} className="grid gap-0.5">
          <button
            type="button"
            aria-pressed={selected.includes(building.id)}
            className={cn("hover:bg-accent rounded-sm px-2 py-1 text-left font-medium", selected.includes(building.id) && "bg-accent")}
            onClick={() => set({ selected: [building.id], tool: "select", storeyId: building.storeys.some((s) => s.id === storeyId) ? storeyId : building.storeys.find((s) => s.level >= 0)!.id })}
          >
            {building.name}
          </button>
          {canEdit && (
            <AddStorey label={`Add a storey on ${building.name}`} text="Add storey" onClick={() => {
              const made = edit((s) => addStorey(s, building.id, "above"))
              if (made) set({ storeyId: made, selected: [made] })
            }} />
          )}
          {building.storeys.toReversed().map((storey) => (
            <button
              key={storey.id}
              type="button"
              aria-pressed={storey.id === storeyId}
              className={cn("hover:bg-accent ml-2 flex justify-between rounded-sm border-l-2 border-transparent px-2 py-1 text-left", storey.id === storeyId && "border-primary bg-accent")}
              onClick={() => set({ storeyId: storey.id, selected: [storey.id], tool: "select" })}
            >
              {storey.name}
              <span className="text-muted-foreground tabular-nums">{storey.height_m.toFixed(1)} m</span>
            </button>
          ))}
          {canEdit && (
            <AddStorey label={`Add a basement under ${building.name}`} text="Add basement" onClick={() => {
              const made = edit((s) => addStorey(s, building.id, "below"))
              if (made) set({ storeyId: made, selected: [made] })
            }} />
          )}
        </div>
      ))}
    </section>
  )
}

function AddStorey({ label, text, onClick }: { label: string; text: string; onClick: () => void }) {
  return (
    <button type="button" aria-label={label} className="text-primary ml-2 rounded-sm px-2 py-0.5 text-left text-[0.8125rem] hover:underline" onClick={onClick}>
      {text}
    </button>
  )
}
