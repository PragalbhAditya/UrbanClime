import { Copy, Trash2 } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { area, compass } from "@/lib/units"
import type { Schemas } from "@/services/api"
import { NumberField, SelectField, TextField } from "./fields"
import { depthOf, duplicateBuilding, find, rectangle, remove, resizeRoom, rotateBuilding, scaleBuilding, type Place } from "./model"
import { corners, edges, facing, signedArea, stretches, type Building, type Opening, type Room, type Scene, type Storey, type Wall } from "./plan" // prettier-ignore
import { anchor, duplicateObject, findObject, groundArea, lineLength, moveObject, siteKind, type SiteObject } from "./site"
import { useStudio } from "./store"

type Library = Schemas["LibraryOut"]
export type Edit = <T>(change: (draft: Scene) => T) => T | undefined
type Props = { library: Library; edit: Edit; canEdit: boolean; onMaterials: () => void }

export const USES: [Room["use"], string][] = [
  ["bedroom", "Bedroom"], ["living", "Living room"], ["kitchen", "Kitchen"], ["bathroom", "Bathroom"], ["study", "Study"],
  ["office", "Office"], ["classroom", "Classroom"], ["conference", "Conference room"], ["laboratory", "Laboratory"],
  ["corridor", "Corridor"], ["utility", "Utility room"], ["stairs", "Stairs"], ["lift", "Lift shaft"], ["other", "Other"],
] // prettier-ignore

const floorArea = (rooms: Room[]) => rooms.reduce((sum, room) => sum + signedArea(corners(room)), 0)

export function Properties(props: Props) {
  const scene = useStudio((s) => s.scene)
  const selected = useStudio((s) => s.selected)
  const set = useStudio((s) => s.set)
  const place = selected.length === 1 ? find(scene, selected[0]) : null

  if (selected.length > 1) {
    return (
      <Panel title={`${selected.length} things selected`}>
        {props.canEdit && (
          <RemoveButton label="Remove all" onClick={() => {
            props.edit((s) => selected.forEach((id) => (find(s, id) || findObject(s, id)) && remove(s, id)))
            set({ selected: [] })
          }} />
        )}
      </Panel>
    )
  }
  const object = selected.length === 1 ? findObject(scene, selected[0]) : undefined
  if (object) {
    return (
      <fieldset disabled={!props.canEdit}>
        <ObjectPanel {...props} object={object} key={object.id} />
      </fieldset>
    )
  }
  if (!place) return <Overview scene={scene} />

  const part = depthOf(place)
  const canGo = [place.building, place.storey, place.room, place.wall].filter((p) => p && p !== part)
  return (
    <div className="grid gap-4">
      {canGo.length > 0 && (
        <nav aria-label="Part of" className="flex flex-wrap gap-x-1 text-[0.8125rem]">
          {canGo.map((p, i) => (
            <span key={p!.id}>
              {i > 0 && <span className="text-muted-foreground mr-1">/</span>}
              <button type="button" className="text-primary hover:underline" onClick={() => set({ selected: [p!.id] })}>
                {"name" in p! ? p.name : "Wall"}
              </button>
            </span>
          ))}
        </nav>
      )}
      <fieldset disabled={!props.canEdit} className="grid gap-4">
        {place.opening ? (
          <OpeningPanel {...props} place={place as Required<Place>} opening={place.opening} />
        ) : place.wall ? (
          <WallPanel {...props} place={place as Required<Place>} wall={place.wall} />
        ) : place.room ? (
          <RoomPanel {...props} place={place as Required<Place>} room={place.room} />
        ) : place.storey ? (
          <StoreyPanel {...props} storey={place.storey} />
        ) : (
          <BuildingPanel {...props} building={place.building} />
        )}
      </fieldset>
    </div>
  )
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-4" aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  )
}

const Pair = ({ children }: { children: ReactNode }) => <div className="grid grid-cols-2 gap-3">{children}</div>

function Facts({ items }: { items: [string, string][] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-3 gap-y-2">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-muted-foreground text-[0.8125rem]">{label}</dt>
          <dd className="font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function RemoveButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button variant="outline" size="sm" onClick={onClick}>
      <Trash2 aria-hidden /> {label}
    </Button>
  )
}

function Remove({ id, label, edit, then = null }: { id: string; label: string; edit: Edit; then?: string | null }) {
  const set = useStudio((s) => s.set)
  return (
    <RemoveButton label={label} onClick={() => {
      if (edit((s) => (remove(s, id), true))) set({ selected: then ? [then] : [] })
    }} />
  )
}

function Overview({ scene }: { scene: Scene }) {
  const storeys = scene.buildings.flatMap((b) => b.storeys)
  const rooms = storeys.flatMap((s) => s.rooms)
  if (scene.buildings.length + scene.objects.length === 0) {
    return (
      <Panel title="Nothing built yet">
        <p>Choose Building on the left and click two opposite corners on the plot, or add one by its size.</p>
      </Panel>
    )
  }
  return (
    <Panel title="This design">
      <Facts items={[
        ["Buildings", String(scene.buildings.length)], ["Rooms", String(rooms.length)],
        ["Total floor area", area(floorArea(rooms), "m2")], ["Storeys", String(storeys.length)],
        ["Trees", String(scene.objects.filter((o) => o.kind === "tree").length)],
        ["Other site objects", String(scene.objects.filter((o) => o.kind !== "tree").length)],
      ]} />
      <p className="text-muted-foreground">Click a building to select it, then click its rooms, walls or windows.</p>
    </Panel>
  )
}

function BuildingPanel({ building, edit }: Props & { building: Building }) {
  const set = useStudio((s) => s.set)
  const change = (values: Partial<Building>) => edit((s) => void Object.assign(find(s, building.id)!.building, values))
  const rooms = building.storeys.flatMap((s) => s.rooms)
  const [x, y] = building.position
  return (
    <Panel title={building.name}>
      <TextField label="Name" value={building.name} onCommit={(name) => change({ name })} />
      <Facts items={[
        ["Total floor area", area(floorArea(rooms), "m2")],
        ["Height above ground", `${(building.base_m + building.storeys.filter((s) => s.level >= 0).reduce((h, s) => h + s.height_m, 0)).toFixed(2)} m`],
      ]} />
      <Pair>
        <NumberField label="East" unit="m" value={x} onCommit={(n) => change({ position: [n, y] })} />
        <NumberField label="North" unit="m" value={y} onCommit={(n) => change({ position: [x, n] })} />
        <NumberField label="Turned anticlockwise" unit="°" value={building.rotation_deg} onCommit={(n) => edit((s) => rotateBuilding(s, building.id, n))} />
        <NumberField label="Ground floor height" unit="m" value={building.base_m} min={-100} max={1000} onCommit={(base_m) => change({ base_m })} />
        <NumberField label="Scale" unit="%" value={100} min={10} max={1000} onCommit={(n) => edit((s) => scaleBuilding(s, building.id, n / 100))} />
      </Pair>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={() => {
          const made = edit((s) => duplicateBuilding(s, building.id))
          if (made) set({ selected: [made] })
        }}>
          <Copy aria-hidden /> Duplicate
        </Button>
        <Remove id={building.id} label="Remove building" edit={edit} />
      </div>
    </Panel>
  )
}

function StoreyPanel({ storey, edit }: Props & { storey: Storey }) {
  const set = useStudio((s) => s.set)
  const change = (values: Partial<Storey>) => edit((s) => void Object.assign(find(s, storey.id)!.storey!, values))
  return (
    <Panel title={storey.name}>
      <TextField label="Name" value={storey.name} onCommit={(name) => change({ name })} />
      <Facts items={[["Floor area", area(floorArea(storey.rooms), "m2")], ["Rooms", String(storey.rooms.length)]]} />
      {storey.rooms.length > 0 && (
        <ul className="grid gap-1" aria-label="Rooms">
          {storey.rooms.map((room) => (
            <li key={room.id}>
              <button type="button" className="hover:bg-accent flex w-full justify-between rounded-sm px-1.5 py-1 text-left" onClick={() => set({ selected: [room.id] })}>
                <span>{room.name}</span>
                <span className="tabular-nums">{area(signedArea(corners(room)), "m2")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <NumberField label="Height, floor to floor" unit="m" value={storey.height_m} min={1.5} max={50} onCommit={(height_m) => change({ height_m })} />
      <Remove id={storey.id} label="Remove storey" edit={edit} />
    </Panel>
  )
}

function constructionOptions(library: Library, kind: "opaque" | "glazing") {
  return library.constructions.filter((c) => c.kind === kind).map((c) => [c.id, c.name] as const)
}

function performance(library: Library, id: string): string {
  const c = library.constructions.find((x) => x.id === id)
  if (!c) return ""
  const heat = `Loses ${c.u_value.toFixed(2)} W/m²K`
  return c.shgc == null ? `${heat}.` : `${heat}. Lets in ${Math.round(c.shgc * 100)}% of solar heat and ${Math.round((c.visible_transmittance ?? 0) * 100)}% of light.`
}

function ConstructionField(props: { label: string; value: string; library: Library; kinds: ("opaque" | "glazing")[]; onChange: (id: string) => void }) {
  return (
    <SelectField
      label={props.label}
      value={props.value}
      options={props.kinds.flatMap((kind) => constructionOptions(props.library, kind))}
      onChange={props.onChange}
      hint={performance(props.library, props.value)}
    />
  )
}

function RoomPanel({ place, room, library, edit, onMaterials }: Props & { place: Required<Place>; room: Room }) {
  const change = (values: Partial<Room>) => edit((s) => void Object.assign(find(s, room.id)!.room!, values))
  const { storey, building } = place
  const size = rectangle(room)
  const beyond = stretches(storey)
  const outside = edges(room).reduce((sum, e) => sum + beyond.get(e.wall.id)!.filter((p) => !p.roomId).reduce((l, p) => l + p.end - p.start, 0), 0)
  const walls = edges(room)
  const longest = walls.toSorted((a, b) => b.length - a.length)[0]!
  const shared = new Set(room.walls.map((w) => w.construction_id))
  return (
    <Panel title={room.name}>
      <TextField label="Name" value={room.name} onCommit={(name) => change({ name })} />
      <SelectField label="Use" value={room.use ?? "other"} options={USES} onChange={(use) => change({ use })} />
      <Facts items={[
        ["Floor area", area(signedArea(corners(room)), "m2")],
        ["Volume", `${(signedArea(corners(room)) * storey.height_m).toFixed(1)} m³`],
        ["Outside walls", `${outside.toFixed(2)} m`],
        ["Longest wall faces", compass(facing(building, longest.a, longest.b))],
      ]} />
      {size ? (
        <Pair>
          <NumberField label="Length" unit="m" value={size.length} min={0.5} max={500} onCommit={(n) => edit((s) => resizeRoom(s, room.id, n, size.width))} />
          <NumberField label="Width" unit="m" value={size.width} min={0.5} max={500} onCommit={(n) => edit((s) => resizeRoom(s, room.id, size.length, n))} />
        </Pair>
      ) : (
        <p className="text-muted-foreground text-[0.8125rem]">Drag a corner to change this room's shape.</p>
      )}
      <Fold title={`${walls.length} walls`}>
        <WallList building={building} walls={walls} />
      </Fold>
      <Fold title="Materials">
        <ConstructionField label="Floor" value={room.floor_construction_id} library={library} kinds={["opaque"]} onChange={(floor_construction_id) => change({ floor_construction_id })} />
        <ConstructionField label="Roof, where nothing is above" value={room.roof_construction_id} library={library} kinds={["opaque"]} onChange={(roof_construction_id) => change({ roof_construction_id })} />
        <SelectField
          label="All walls of this room"
          value={shared.size === 1 ? [...shared][0]! : ""}
          options={[...(shared.size === 1 ? [] : [["", "Different walls"] as const]), ...constructionOptions(library, "opaque")]}
          onChange={(id) => id && edit((s) => find(s, room.id)!.room!.walls.forEach((w) => (w.construction_id = id)))}
        />
        <Button variant="link" size="sm" className="justify-self-start px-0" onClick={onMaterials}>
          See all materials and their sources
        </Button>
      </Fold>
      <Fold title="People, equipment and air">
        <p className="text-muted-foreground text-[0.8125rem]">
          The thermal simulation uses exactly these numbers. Nothing is filled in for you.
        </p>
        <Pair>
          <NumberField label="People" value={room.people} min={0} max={10000} onCommit={(people) => change({ people })} />
          <NumberField label="Lighting" unit="W/m²" value={room.lighting_w_m2} min={0} max={500} onCommit={(n) => change({ lighting_w_m2: n })} />
          <NumberField label="Equipment" unit="W/m²" value={room.equipment_w_m2} min={0} max={5000} onCommit={(n) => change({ equipment_w_m2: n })} />
          <NumberField label="Air changes" unit="per hour" value={room.air_changes_per_hour} min={0} max={100} onCommit={(n) => change({ air_changes_per_hour: n })} />
          <NumberField label="Heat below" unit="°C" value={room.hvac.heating_setpoint_c ?? null} min={5} max={35}
            onCommit={(n) => change({ hvac: { ...room.hvac, heating_setpoint_c: n } })} onClear={() => change({ hvac: { ...room.hvac, heating_setpoint_c: null } })} />
          <NumberField label="Cool above" unit="°C" value={room.hvac.cooling_setpoint_c ?? null} min={10} max={40}
            onCommit={(n) => change({ hvac: { ...room.hvac, cooling_setpoint_c: n } })} onClear={() => change({ hvac: { ...room.hvac, cooling_setpoint_c: null } })} />
        </Pair>
        <p className="text-muted-foreground text-[0.8125rem]">Leave heating or cooling empty when there is none.</p>
      </Fold>
      <Remove id={room.id} label="Remove room" edit={edit} />
    </Panel>
  )
}

function Fold({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="border-t pt-3">
      <summary className="cursor-pointer font-medium">{title}</summary>
      <div className="mt-3 grid gap-3">{children}</div>
    </details>
  )
}

function WallList({ building, walls }: { building: Building; walls: ReturnType<typeof edges> }) {
  const set = useStudio((s) => s.set)
  return (
    <ul className="grid gap-1">
      {walls.map(({ wall, a, b, length }) => (
        <li key={wall.id}>
          <button type="button" className="hover:bg-accent flex w-full justify-between rounded-sm px-1.5 py-1 text-left" onClick={() => set({ selected: [wall.id] })}>
            <span>Faces {compass(facing(building, a, b))}</span>
            <span className="tabular-nums">{length.toFixed(2)} m</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

function WallPanel({ place, wall, library, edit }: Props & { place: Required<Place>; wall: Wall }) {
  const set = useStudio((s) => s.set)
  const edge = edges(place.room).find((e) => e.wall.id === wall.id)!
  const parts = stretches(place.storey).get(wall.id)!
  const names = new Map(place.storey.rooms.map((r) => [r.id, r.name]))
  return (
    <Panel title={`Wall of ${place.room.name}`}>
      <Facts items={[
        ["Length", `${edge.length.toFixed(2)} m`], ["Faces", compass(facing(place.building, edge.a, edge.b))],
        ["Height", `${place.storey.height_m.toFixed(2)} m`],
        ["Other side", [...new Set(parts.map((p) => (p.roomId ? names.get(p.roomId)! : "Outside")))].join(", ")],
      ]} />
      <ConstructionField label="Made of" value={wall.construction_id} library={library} kinds={["opaque"]} onChange={(id) => edit((s) => void (find(s, wall.id)!.wall!.construction_id = id))} />
      {wall.openings.length > 0 && (
        <ul className="grid gap-1" aria-label="Windows and doors">
          {wall.openings.map((o) => (
            <li key={o.id}>
              <button type="button" className="hover:bg-accent flex w-full justify-between rounded-sm px-1.5 py-1 text-left" onClick={() => set({ selected: [o.id] })}>
                <span>{o.kind === "window" ? "Window" : "Door"}</span>
                <span className="tabular-nums">{o.width_m.toFixed(2)} × {o.height_m.toFixed(2)} m</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="text-muted-foreground text-[0.8125rem]">Lengths run along the middle of the wall.</p>
    </Panel>
  )
}

const FRAMES: [Opening["frame"], string][] = [["none", "No frame"], ["aluminium", "Aluminium"], ["steel", "Steel"], ["wood", "Wood"], ["upvc", "uPVC"]]
const BLINDS: [Opening["blind"], string][] = [["none", "None"], ["interior", "Inside"], ["exterior", "Outside"]]

function OpeningPanel({ place, opening, library, edit }: Props & { place: Required<Place>; opening: Opening }) {
  const change = (values: Partial<Opening>) => edit((s) => void Object.assign(find(s, opening.id)!.opening!, values))
  const edge = edges(place.room).find((e) => e.wall.id === place.wall.id)!
  const window = opening.kind === "window"
  return (
    <Panel title={window ? "Window" : "Door"}>
      <Facts items={[["Faces", compass(facing(place.building, edge.a, edge.b))], ["Area", `${(opening.width_m * opening.height_m).toFixed(2)} m²`]]} />
      <Pair>
        <NumberField label="Width" unit="m" value={opening.width_m} min={0.1} max={edge.length - opening.offset_m} onCommit={(width_m) => change({ width_m })} />
        <NumberField label="Height" unit="m" value={opening.height_m} min={0.1} max={place.storey.height_m - opening.sill_m} onCommit={(height_m) => change({ height_m })} />
        <NumberField label="From the wall's start" unit="m" value={opening.offset_m} min={0} max={edge.length - opening.width_m} onCommit={(offset_m) => change({ offset_m })} />
        <NumberField label="Above the floor" unit="m" value={opening.sill_m} min={0} max={place.storey.height_m - opening.height_m} onCommit={(sill_m) => change({ sill_m })} />
      </Pair>
      <ConstructionField label={window ? "Glass" : "Made of"} value={opening.construction_id} library={library} kinds={window ? ["glazing"] : ["opaque", "glazing"]} onChange={(construction_id) => change({ construction_id })} />
      <SelectField label="Frame" value={opening.frame ?? "none"} options={FRAMES} onChange={(frame) => change({ frame })} />
      <Pair>
        <NumberField label="Overhang depth" unit="m" value={opening.overhang_m} min={0} max={10} onCommit={(overhang_m) => change({ overhang_m })} />
        <NumberField label="Side fin depth" unit="m" value={opening.fin_m} min={0} max={10} onCommit={(fin_m) => change({ fin_m })} />
      </Pair>
      <SelectField label="Blind" value={opening.blind ?? "none"} options={BLINDS} onChange={(blind) => change({ blind })} />
      <Remove id={opening.id} label={window ? "Remove window" : "Remove door"} edit={edit} then={place.wall.id} />
    </Panel>
  )
}

type Values = Partial<Record<"name" | "material_id", string> & Record<"width_m" | "height_m" | "length_m" | "rotation_deg" | "clearance_m" | "crown_m" | "crown_base_m" | "light_through", number>>

function ObjectPanel({ object, library, edit }: Props & { object: SiteObject }) {
  const set = useStudio((s) => s.set)
  const change = (values: Values) => edit((s) => void Object.assign(findObject(s, object.id)!, values))
  const [x, y] = anchor(object)
  const move = (to: [number, number]) => edit((s) => moveObject(findObject(s, object.id)!, [to[0] - x, to[1] - y]))
  const label = siteKind(object.kind)!.label
  const material = "material_id" in object ? library.materials.find((m) => m.id === object.material_id) : null
  return (
    <Panel title={object.name || label}>
      <TextField label="Name" value={object.name} onCommit={(name) => change({ name })} />
      <Facts items={[
        ["Kind", label],
        [object.shape === "tree" ? "Ground under its crown" : "Ground covered", area(groundArea(object), "m2")],
        ...(object.shape === "strip" ? [["Length", `${lineLength(object.points).toFixed(2)} m`] as [string, string]] : []),
      ]} />
      <Pair>
        <NumberField label={"points" in object ? "First point, east" : "East"} unit="m" value={x} min={-20000} max={20000} onCommit={(n) => move([n, y])} />
        <NumberField label={"points" in object ? "First point, north" : "North"} unit="m" value={y} min={-20000} max={20000} onCommit={(n) => move([x, n])} />
        {object.shape === "strip" && (
          <>
            <NumberField label="Width" unit="m" value={object.width_m} min={0.05} max={100} onCommit={(width_m) => change({ width_m })} />
            {object.kind === "boundary_wall" && <NumberField label="Height" unit="m" value={object.height_m} min={0} max={20} onCommit={(height_m) => change({ height_m })} />}
          </>
        )}
        {object.shape === "tree" && (
          <>
            <NumberField label="Height" unit="m" value={object.height_m} min={object.crown_base_m + 0.1} max={100} onCommit={(height_m) => change({ height_m })} />
            <NumberField label="Crown width" unit="m" value={object.crown_m} min={0.2} max={60} onCommit={(crown_m) => change({ crown_m })} />
            <NumberField label="Crown starts at" unit="m" value={object.crown_base_m} min={0} max={object.height_m - 0.1} onCommit={(crown_base_m) => change({ crown_base_m })} />
            <NumberField label="Sunlight through crown" unit="%" value={object.light_through * 100} min={0} max={100} onCommit={(n) => change({ light_through: n / 100 })} />
          </>
        )}
        {object.shape === "block" && (
          <>
            <NumberField label="Length" unit="m" value={object.length_m} min={0.05} max={500} onCommit={(length_m) => change({ length_m })} />
            <NumberField label="Width" unit="m" value={object.width_m} min={0.05} max={500} onCommit={(width_m) => change({ width_m })} />
            <NumberField label="Top" unit="m" value={object.height_m} min={object.clearance_m + 0.02} max={300} onCommit={(height_m) => change({ height_m })} />
            <NumberField label="Open below" unit="m" value={object.clearance_m} min={0} max={object.height_m - 0.02} onCommit={(clearance_m) => change({ clearance_m })} />
            <NumberField label="Turned anticlockwise" unit="°" value={object.rotation_deg} min={-360} max={360} onCommit={(rotation_deg) => change({ rotation_deg })} />
          </>
        )}
      </Pair>
      {object.shape === "tree" && (
        <p className="text-muted-foreground text-[0.8125rem]">
          New trees let 3% of direct sunlight through, SOLWEIG's default. Change it if you know the species.
        </p>
      )}
      {material && "material_id" in object && (
        <SelectField
          label="Surface"
          value={object.material_id}
          options={library.materials.map((m) => [m.id, m.name] as const)}
          onChange={(material_id) => change({ material_id })}
          hint={`Absorbs ${Math.round(material.solar_absorptance * 100)}% of sunlight.`}
        />
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={() => {
          const made = edit((s) => duplicateObject(s, object.id))
          if (made) set({ selected: [made] })
        }}>
          <Copy aria-hidden /> Duplicate
        </Button>
        <Remove id={object.id} label="Remove" edit={edit} />
      </div>
    </Panel>
  )
}
