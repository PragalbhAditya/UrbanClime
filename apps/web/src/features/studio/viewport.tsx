import { Edges, Grid, Line, OrbitControls, OrthographicCamera, PerspectiveCamera } from "@react-three/drei"
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber"
import { useEffect, useMemo, useRef, useState } from "react"
import * as THREE from "three"
import type { Schemas } from "@/services/api"
import { elevations, find, moveCorner, rectangleBetween } from "./model"
import { corners, distance, edges, holes, middle, minus, plus, snap, stretches, toBuilding, toSite, type Building, type Room, type Scene, type Storey, type XY } from "./plan" // prettier-ignore
import { anchor, findObject, moveObject, siteKind, type SiteObject } from "./site"
import type { Grid as SurfaceGrid, Result } from "./results"
import { isLit, useStudio, useSun, type Tool } from "./store"
import { ResultSurfaces, SunLight } from "./sun-view"
import { TREE_COLOR } from "./tools"

type Library = Schemas["LibraryOut"]
export type Surroundings = Schemas["SurroundingsOut"]
export type Actions = {
  draw: (tool: Tool, points: XY[]) => void
  place: (wallId: string, at: number) => void
  say: (error: unknown) => void
}

const SELECTED = "#ab3018"
const TEAL = "#0f5c63"
const UP = new THREE.Vector3(0, 0, 1)

const shapeOf = (points: XY[]) => new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)))
const slab = (points: XY[], thickness: number) => new THREE.ExtrudeGeometry(shapeOf(points), { depth: thickness, bevelEnabled: false })

export type Look = { thickness: number; color: string; glass: boolean }
export function looks(library: Library): Map<string, Look> {
  return new Map(
    library.constructions.map((c) => [
      c.id,
      { thickness: c.layers.reduce((sum, l) => sum + l.thickness_m, 0) || 0.02, color: c.color, glass: c.kind === "glazing" },
    ]),
  )
}

/** The size of everything worth seeing, so the camera and the grid can fit it. */
export function extent(scene: Scene, around: Surroundings | undefined): { center: XY; size: number } {
  const plot = (around?.plot as { coordinates: XY[][] } | null | undefined)?.coordinates[0] ?? []
  const built = scene.buildings.flatMap((b) => b.storeys.flatMap((s) => s.rooms.flatMap((r) => corners(r).map((p) => toSite(b, p)))))
  const things = scene.objects.flatMap((o) => ("points" in o ? o.points : [o.position]))
  return bounds([...plot, ...built, ...things])
}

function bounds(all: XY[]): { center: XY; size: number } {
  if (all.length === 0) return { center: [0, 0], size: 40 }
  const [xs, ys] = [all.map((p) => p[0]), all.map((p) => p[1])]
  const [west, east, south, north] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  return { center: [(west + east) / 2, (south + north) / 2], size: Math.max(east - west, north - south, 10) }
}

/** The corners of a result's surface, seen from above. */
function outline({ origin, u, v, cell_u, cell_v, nu, nv }: SurfaceGrid): XY[] {
  const at = (axis: 0 | 1, a: number, b: number) => origin[axis]! + u[axis]! * a + v[axis]! * b
  return [0, nu * cell_u].flatMap((a) => [0, nv * cell_v].map((b): XY => [at(0, a, b), at(1, a, b)]))
}

type Props = {
  library: Library
  around: Surroundings | undefined
  canEdit: boolean
  actions: Actions
  onPointer: (text: string) => void
  onTurn: (radians: number) => void
  frame: number // change it to look at everything again
  result: Result | null
}

export default function Viewport(props: Props) {
  const view = useStudio((s) => s.view)
  const tool = useStudio((s) => s.tool)
  const scene = useStudio((s) => s.scene)
  const sunny = useSun(isLit)
  const focus = useSun((s) => s.focus)
  const fit = useMemo(() => extent(scene, props.around), [scene, props.around])
  return (
    <Canvas
      shadows="percentage"
      gl={{ antialias: true, preserveDrawingBuffer: true }}
      style={{ cursor: tool === "select" ? "default" : "crosshair", touchAction: "none" }}
      data-testid="canvas"
    >
      <color attach="background" args={["#eef2f2"]} />
      {sunny ? (
        <SunLight zone={props.around?.time_zone ?? "UTC"} fit={fit} />
      ) : (
        <>
          <hemisphereLight args={["#ffffff", "#b9c4c0", 2.2]} up={UP} />
          <directionalLight position={[-40, -60, 90]} intensity={1.6} />
        </>
      )}
      <CameraRig key={`${view}-${props.frame}-${focus?.[0]?.object_id ?? ""}`} around={props.around} onTurn={props.onTurn} />
      <Ground around={props.around} />
      <Section />
      <Buildings {...props} />
      <SiteObjects {...props} />
      <Drawing {...props} />
      {props.result && <ResultSurfaces result={props.result} onPointer={props.onPointer} />}
    </Canvas>
  )
}

function CameraRig({ around, onTurn }: Pick<Props, "around" | "onTurn">) {
  const view = useStudio((s) => s.view)
  const dragging = useStudio((s) => s.dragging)
  const size = useThree((s) => s.size)
  const camera = useThree((s) => s.camera)
  const [focus] = useState(() => useSun.getState().focus)
  const [fit] = useState(() => (focus ? bounds(focus.flatMap(outline)) : extent(useStudio.getState().scene, around)))
  const [x, y] = fit.center
  const z = focus?.[0]?.origin[2] ?? 0
  const far = fit.size * 40 + 500
  const back = fit.size * Math.max(1, size.height / size.width) // further away on a tall, narrow screen
  const zoom = Math.min(size.width, size.height) / (fit.size * 1.35)
  useFrame(() => {
    const ahead = new THREE.Vector3(0, view === "plan" ? 1 : 0, view === "plan" ? 0 : -1).applyQuaternion(camera.quaternion)
    const heading = Math.atan2(ahead.x, ahead.y)
    onTurn(view === "plan" ? 0 : -heading)
  })
  const target: [number, number, number] = [x, y, z]
  return (
    <>
      {view === "plan" && (
        <OrthographicCamera makeDefault up={[0, 1, 0]} position={[x, y, 500]} zoom={zoom} near={0.1} far={2000} />
      )}
      {view === "perspective" && (
        <PerspectiveCamera makeDefault up={UP} fov={40} position={[x - back * 0.85, y - back * 1.35, z + back * 1.05]} near={0.1} far={far} />
      )}
      {view === "orthographic" && (
        <OrthographicCamera makeDefault up={UP} position={[x - fit.size, y - fit.size, z + fit.size]} zoom={zoom} near={-far} far={far} />
      )}
      <OrbitControls
        makeDefault
        target={target}
        enabled={!dragging}
        enableRotate={view !== "plan"}
        enableDamping={false}
        maxPolarAngle={view === "plan" ? Math.PI : Math.PI / 2 - 0.02}
        mouseButtons={{ LEFT: view === "plan" ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN }}
      />
    </>
  )
}

/** Cuts the model open so the inside shows. */
function Section() {
  const section = useStudio((s) => s.section)
  const gl = useThree((s) => s.gl)
  const invalidate = useThree((s) => s.invalidate)
  useEffect(() => {
    // eslint-disable-next-line react-hooks/immutability -- this is how three.js clips
    gl.clippingPlanes = section === null ? [] : [new THREE.Plane(new THREE.Vector3(0, 1, 0), -section)]
    invalidate()
    return () => {
      gl.clippingPlanes = []
    }
  }, [gl, section, invalidate])
  return null
}

const FLAT: Record<string, { color: string; z: number }> = {
  vegetation: { color: "#b9d3b2", z: 0.01 },
  water: { color: "#a9cbdc", z: 0.015 },
  adjacent_plot: { color: "#dcd6e4", z: 0.012 },
}

function Ground({ around }: Pick<Props, "around">) {
  const cell = useStudio((s) => (s.view === "plan" ? 1 : 5))
  const plot = (around?.plot as { coordinates: XY[][] } | null | undefined)?.coordinates
  const land = useMemo(() => {
    if (!plot) return null
    const shape = shapeOf(plot[0]!)
    for (const ring of plot.slice(1)) shape.holes.push(new THREE.Path(ring.map(([x, y]) => new THREE.Vector2(x, y))))
    return new THREE.ShapeGeometry(shape)
  }, [plot])
  return (
    <group>
      <Grid
        rotation={[Math.PI / 2, 0, 0]}
        position={[0, 0, -0.03]}
        args={[1, 1]}
        cellSize={cell}
        sectionSize={cell * 10}
        cellColor="#cbd6d6"
        sectionColor="#a9babb"
        cellThickness={0.6}
        sectionThickness={0.9}
        infiniteGrid
        fadeDistance={2500}
        side={THREE.DoubleSide}
      />
      <axesHelper args={[3]} position={[0, 0, 0.03]} />
      {land && (
        <mesh geometry={land} position={[0, 0, -0.01]} receiveShadow>
          <meshStandardMaterial color="#dfe8dc" />
        </mesh>
      )}
      {plot?.map((ring, i) => <Line key={i} points={ring.map(([x, y]) => [x, y, 0.05] as const)} color={TEAL} lineWidth={2.5} />)}
      {around?.features.map((f) => <Neighbour key={f.id} feature={f} />)}
    </group>
  )
}

/** What stands around the plot. Something of unknown height stays flat: its height is never guessed. */
function Neighbour({ feature }: { feature: Schemas["NearbyOut"] }) {
  const { kind, height_m: height } = feature
  const { type, coordinates } = feature.geometry as { type: string; coordinates: unknown }
  const outline = type === "Polygon" ? (coordinates as XY[][])[0]! : null
  const solid = useMemo(() => {
    if (!outline) return null
    return kind === "building" && height ? slab(outline, height) : new THREE.ShapeGeometry(shapeOf(outline))
  }, [outline, kind, height])
  if (outline && solid) {
    const flat = FLAT[kind]
    return (
      <group raycast={() => null}>
        <mesh geometry={solid} position={[0, 0, flat?.z ?? 0.014]} raycast={() => null} castShadow={kind === "building" && !!height} receiveShadow>
          <meshStandardMaterial color={flat?.color ?? "#c6cdcf"} transparent={kind === "building" && !height} opacity={height || flat ? 1 : 0.5} />
        </mesh>
      </group>
    )
  }
  if (type === "LineString") {
    return <Line points={(coordinates as XY[]).map(([x, y]) => [x, y, 0.03] as const)} color={kind === "road" ? "#9aa3a7" : "#bda88f"} lineWidth={kind === "road" ? 3 : 1.5} raycast={() => null} />
  }
  if (type === "Point" && kind === "tree") {
    const [x, y] = coordinates as XY
    return (
      <mesh position={[x, y, height ? height * 0.6 : 0.04]} scale={height ? [height * 0.3, height * 0.3, height * 0.4] : [1, 1, 0.01]} raycast={() => null}>
        <sphereGeometry args={[1, 16, 12]} />
        <meshStandardMaterial color="#8fb58f" transparent opacity={0.8} />
      </mesh>
    )
  }
  return null
}

/** Rooms, walls and storeys that should be drawn, given the storey being edited and the cutaway. */
function visible(building: Building, storeyId: string | null, open: boolean): Storey[] {
  const active = building.storeys.find((s) => s.id === storeyId)
  return open && active ? building.storeys.filter((s) => s.level <= active.level) : building.storeys
}

function Buildings({ library, canEdit, actions }: Props) {
  const scene = useStudio((s) => s.scene)
  const look = useMemo(() => looks(library), [library])
  return scene.buildings.map((building) => (
    <BuildingMesh key={building.id} building={building} look={look} canEdit={canEdit} actions={actions} />
  ))
}

type MeshProps = { look: Map<string, Look>; canEdit: boolean; actions: Actions }

/** Drag something over the ground in half-metre steps. The whole drag is one step to undo. */
function useDrag(enabled: boolean, position: XY, move: (to: XY, key: string) => void) {
  const drag = useRef<{ from: XY; start: XY; key: string } | null>(null)
  const ground = (event: ThreeEvent<PointerEvent>): XY | null => {
    const hit = event.ray.intersectPlane(new THREE.Plane(UP, 0), new THREE.Vector3())
    return hit && [hit.x, hit.y]
  }
  const half = (n: number) => Math.round(n * 2) / 2
  return {
    onPointerDown: (event: ThreeEvent<PointerEvent>) => {
      const from = enabled && event.button === 0 && ground(event)
      if (!from) return
      event.stopPropagation()
      ;(event.target as Element).setPointerCapture(event.pointerId)
      drag.current = { from, start: position, key: `drag-${event.timeStamp}` }
      useStudio.setState({ dragging: true })
    },
    onPointerMove: (event: ThreeEvent<PointerEvent>) => {
      const at = drag.current && ground(event)
      if (!at || !drag.current) return
      const { from, start, key } = drag.current
      const by = minus(at, from)
      move(plus(start, [half(by[0]), half(by[1])]), key)
    },
    onPointerUp: () => {
      if (drag.current) useStudio.setState({ dragging: false, merging: null })
      drag.current = null
    },
  }
}

function BuildingMesh({ building, look, canEdit, actions }: MeshProps & { building: Building }) {
  const storeyId = useStudio((s) => s.storeyId)
  // Hidden storeys would cast no shadow, so buildings stay whole while the sun is on.
  const sunny = useSun(isLit)
  const inside = useSun((s) => s.on && s.inside)
  const open = (useStudio((s) => s.cutaway || s.view === "plan") || inside) && !sunny
  const chosen = useStudio((s) => s.selected.includes(building.id))
  const tool = useStudio((s) => s.tool)
  const heights = elevations(building)
  const active = building.storeys.some((s) => s.id === storeyId)
  const drag = useDrag(chosen && tool === "select" && canEdit, building.position, (to, key) =>
    useStudio.getState().change((s) => void (find(s, building.id)!.building.position = to), key),
  )
  return (
    <group
      position={[building.position[0], building.position[1], 0]}
      rotation={[0, 0, (building.rotation_deg * Math.PI) / 180]}
      {...drag}
    >
      {visible(building, storeyId, open && active).map((storey) => (
        <group key={storey.id} position={[0, 0, heights.get(storey.id)!]}>
          <StoreyMesh
            storey={storey}
            building={building}
            look={look}
            actions={actions}
            roof={!(open && active && storey.id === storeyId)}
            active={storey.id === storeyId}
            whole={chosen}
          />
          {storey.id === storeyId && canEdit && <Corners storey={storey} building={building} z={0} />}
        </group>
      ))}
    </group>
  )
}

type StoreyProps = Pick<MeshProps, "look" | "actions"> & { storey: Storey; building: Building; roof: boolean; active: boolean; whole: boolean }

function StoreyMesh({ storey, building, look, actions, roof, active, whole }: StoreyProps) {
  const selected = useStudio((s) => s.selected)
  const tool = useStudio((s) => s.tool)
  const view = useStudio((s) => s.view)
  const cuts = holes(storey)
  const beyond = stretches(storey)
  const sunny = useSun(isLit)
  const cutHeight = view === "plan" && active && !sunny ? Math.min(1.5, storey.height_m) : storey.height_m

  /** The first click picks the building. Once you are in it, clicks pick its parts. */
  const pick = (event: ThreeEvent<MouseEvent>, wanted: string) => {
    if (tool !== "select" || event.delta > 4) return
    event.stopPropagation()
    const { selected: now, set, storeyId } = useStudio.getState()
    const inBuilding = building.storeys.some((s) => s.id === storeyId) && now.length > 0
    const target = inBuilding ? wanted : building.id
    const next = event.shiftKey ? (now.includes(target) ? now.filter((x) => x !== target) : [...now, target]) : [target]
    set({ selected: next, storeyId: storey.id })
  }

  return storey.rooms.map((room) => {
    const floor = look.get(room.floor_construction_id)
    const top = look.get(room.roof_construction_id)
    const isChosen = whole || selected.includes(room.id) || selected.includes(storey.id)
    return (
      <group key={room.id}>
        <Slab points={corners(room)} thickness={floor?.thickness ?? 0.15} z={-(floor?.thickness ?? 0.15)} color={isChosen ? "#e6b9ad" : (floor?.color ?? "#bbb")} onClick={(e) => pick(e, room.id)} />
        {roof && <Slab points={corners(room)} thickness={top?.thickness ?? 0.15} z={storey.height_m - (top?.thickness ?? 0.15)} color={isChosen ? "#e6b9ad" : (top?.color ?? "#bbb")} onClick={(e) => pick(e, room.id)} />}
        {edges(room).map(({ wall, a, b, length }, i) => {
          const parts = beyond.get(wall.id) ?? []
          const t = look.get(wall.construction_id)?.thickness ?? 0.2
          const angle = Math.atan2(b[1] - a[1], b[0] - a[0])
          const wallChosen = isChosen || selected.includes(wall.id)
          return (
            // X runs along the wall, Y up it, and Z out of the room.
            <group key={wall.id} position={[a[0], a[1], 0]} rotation={[Math.PI / 2, 0, angle, "ZXY"]}>
                {parts.map((part) => (
                  <WallPart
                    key={part.start}
                    start={part.start - (part.start < 0.01 && !part.wallId && convex(room, i) ? t / 2 : 0)}
                    end={part.end + (part.end > length - 0.01 && !part.wallId && convex(room, (i + 1) % room.walls.length) ? t / 2 : 0)}
                    height={cutHeight}
                    inner={t / 2}
                    outer={part.wallId ? 0 : t / 2}
                    cuts={cuts.get(wall.id)!}
                    color={wallChosen ? "#d9826d" : (look.get(wall.construction_id)?.color ?? "#ccc")}
                    onClick={(event) => {
                      if ((tool === "window" || tool === "door") && event.delta <= 4) {
                        event.stopPropagation()
                        const local = toBuilding(building, [event.point.x, event.point.y])
                        actions.place(wall.id, project(local, a, b) * length)
                      } else pick(event, wall.id)
                    }}
                  />
                ))}
                {wall.openings.filter((o) => o.sill_m < cutHeight).map((o) => {
                  const kind = look.get(o.construction_id)
                  const chosen = isChosen || selected.includes(o.id)
                  const height = Math.min(o.height_m, cutHeight - o.sill_m)
                  const x = o.offset_m + o.width_m / 2
                  return (
                    <group key={o.id} onClick={(e) => pick(e, o.id)}>
                      <mesh position={[x, o.sill_m + height / 2, 0]} castShadow={!kind?.glass} receiveShadow>
                        <boxGeometry args={[o.width_m, height, kind?.glass ? 0.04 : 0.06]} />
                        <meshStandardMaterial color={chosen ? SELECTED : (kind?.color ?? "#9cc4cc")} transparent={kind?.glass} opacity={kind?.glass ? 0.45 : 1} side={THREE.DoubleSide} />
                        <Edges color={chosen ? SELECTED : "#5b6d72"} />
                      </mesh>
                      {o.overhang_m > 0 && o.sill_m + o.height_m <= cutHeight && (
                        <mesh position={[x, o.sill_m + o.height_m + 0.04, t / 2 + o.overhang_m / 2]} castShadow receiveShadow>
                          <boxGeometry args={[o.width_m, 0.08, o.overhang_m]} />
                          <meshStandardMaterial color="#c3c8c7" />
                        </mesh>
                      )}
                      {o.fin_m > 0 && [o.offset_m - 0.03, o.offset_m + o.width_m + 0.03].map((at) => (
                        <mesh key={at} position={[at, o.sill_m + height / 2, t / 2 + o.fin_m / 2]} castShadow receiveShadow>
                          <boxGeometry args={[0.06, height, o.fin_m]} />
                          <meshStandardMaterial color="#c3c8c7" />
                        </mesh>
                      ))}
                    </group>
                  )
                })}
            </group>
          )
        })}
      </group>
    )
  })
}

const project = (p: XY, a: XY, b: XY) =>
  Math.min(1, Math.max(0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / distance(a, b) ** 2))

function convex(room: Room, i: number): boolean {
  const points = corners(room)
  const [p, q, r] = [points.at(i - 1)!, points[i]!, points[(i + 1) % points.length]!]
  return (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0]) > 0
}

function Slab(props: { points: XY[]; thickness: number; z: number; color: string; onClick: (e: ThreeEvent<MouseEvent>) => void }) {
  const { points, thickness } = props
  const key = JSON.stringify(points)
  const geometry = useMemo(() => slab(JSON.parse(key) as XY[], thickness), [key, thickness])
  return (
    <mesh geometry={geometry} position={[0, 0, props.z]} onClick={props.onClick} castShadow receiveShadow>
      <meshStandardMaterial color={props.color} />
      <Edges color="#66777b" threshold={30} />
    </mesh>
  )
}

type WallPartProps = {
  start: number; end: number; height: number; inner: number; outer: number; color: string
  cuts: { left: number; right: number; low: number; high: number }[]
  onClick: (event: ThreeEvent<MouseEvent>) => void
} // prettier-ignore

function WallPart({ start, end, height, inner, outer, cuts, color, onClick }: WallPartProps) {
  const open = JSON.stringify(cuts.filter((c) => c.left >= start - 0.02 && c.right <= end + 0.02 && c.low < height).map((c) => [c.left, c.right, c.low, Math.min(c.high, height)]))
  const geometry = useMemo(() => {
    const shape = shapeOf([[start, 0], [end, 0], [end, height], [start, height]])
    for (const [left, right, low, high] of JSON.parse(open) as [number, number, number, number][]) {
      // Holes that touch the edge break the triangulation, so they stop a hair short of it.
      const [l, r, b, t] = [Math.max(left, start + 1e-3), Math.min(right, end - 1e-3), Math.max(low, 1e-3), Math.min(high, height - 1e-3)]
      shape.holes.push(new THREE.Path([[l, b], [l, t], [r, t], [r, b]].map(([x, y]) => new THREE.Vector2(x, y))))
    }
    return new THREE.ExtrudeGeometry(shape, { depth: inner + outer, bevelEnabled: false }).translate(0, 0, -inner)
  }, [start, end, height, inner, outer, open])
  return (
    <mesh geometry={geometry} onClick={onClick} castShadow receiveShadow>
      <meshStandardMaterial color={color} />
      <Edges color="#66777b" threshold={30} />
    </mesh>
  )
}

/** Handles on the corners of the selected room. */
function Corners({ storey, building, z }: { storey: Storey; building: Building; z: number }) {
  const selected = useStudio((s) => s.selected)
  const camera = useThree((s) => s.camera)
  const room = storey.rooms.find((r) => selected.includes(r.id))
  const drag = useRef<{ id: string; key: string } | null>(null)
  if (!room) return null
  const others = storey.rooms.flatMap((r) => r.walls).filter((w) => !room.walls.some((mine) => distance(mine.start, w.start) < 0.01))
  return room.walls.map((wall) => (
    <mesh
      key={wall.id}
      position={[wall.start[0], wall.start[1], z + 0.1]}
      scale={camera instanceof THREE.OrthographicCamera ? 7 / camera.zoom : 0.3}
      renderOrder={10}
      onPointerDown={(event) => {
        event.stopPropagation()
        ;(event.target as Element).setPointerCapture(event.pointerId)
        drag.current = { id: wall.id, key: `drag-${event.timeStamp}` }
        useStudio.setState({ dragging: true })
      }}
      onPointerMove={(event) => {
        if (!drag.current) return
        const base = elevations(building).get(storey.id)!
        const hit = event.ray.intersectPlane(new THREE.Plane(UP, -base), new THREE.Vector3())
        if (!hit) return
        const to = snap(toBuilding(building, [hit.x, hit.y]), { points: others.map((w) => w.start), lines: [], reach: 0.25, step: 0.1 })
        const { id, key } = drag.current
        useStudio.getState().change((s) => moveCorner(s, id, to), key)
      }}
      onPointerUp={() => {
        drag.current = null
        useStudio.setState({ dragging: false, merging: null })
      }}
    >
      <sphereGeometry args={[1, 16, 12]} />
      <meshBasicMaterial color={SELECTED} depthTest={false} />
    </mesh>
  ))
}

const NEEDS: Partial<Record<Tool, number>> = { building: 2, room: 2, partition: 2 }
const needs = (tool: Tool) => {
  const shape = siteKind(tool)?.shape
  return shape === "tree" || shape === "block" ? 1 : NEEDS[tool]
}

/** Turns clicks on the ground, or on the storey being edited, into points. */
function Drawing({ around, actions, onPointer }: Props) {
  const tool = useStudio((s) => s.tool)
  const scene = useStudio((s) => s.scene)
  const storeyId = useStudio((s) => s.storeyId)
  const camera = useThree((s) => s.camera)
  const [points, setPoints] = useState<XY[]>([])
  const [hover, setHover] = useState<XY | null>(null)
  const [last, setLast] = useState(tool)
  if (last !== tool) {
    setLast(tool)
    setPoints([])
    setHover(null)
  }
  const place = find(scene, storeyId ?? undefined)
  const site = siteKind(tool)
  const onSite = tool === "building" || tool === "outline" || !!site
  const freehand = tool === "outline" ? 3 : site?.shape === "area" ? 3 : site?.shape === "strip" ? 2 : 0 // fewest points
  const building = onSite ? null : place?.building
  const z = building && place?.storey ? elevations(building).get(place.storey.id)! : 0

  const guides = useMemo(() => {
    if (onSite) {
      const plot = (around?.plot as { coordinates: XY[][] } | null | undefined)?.coordinates[0] ?? []
      const footprints = scene.buildings.flatMap((b) => b.storeys[0]!.rooms.flatMap((r) => corners(r).map((p) => toSite(b, p))))
      const things = scene.objects.flatMap((o) => ("points" in o ? o.points : []))
      return { points: [...plot, ...footprints, ...things], lines: plot.slice(1).map((p, i) => [plot[i]!, p] as [XY, XY]) }
    }
    const rooms = place?.building.storeys.filter((s) => s.id === storeyId || s.level === (place.storey?.level ?? 0) - 1).flatMap((s) => s.rooms) ?? []
    return { points: rooms.flatMap(corners), lines: rooms.flatMap((r) => edges(r).map((e) => [e.a, e.b] as [XY, XY])) }
  }, [onSite, around, scene, place, storeyId])

  /** How many metres about twelve pixels are, where the pointer is. */
  const reachOf = (event: ThreeEvent<PointerEvent | MouseEvent>) => {
    const metres = camera instanceof THREE.OrthographicCamera ? 12 / camera.zoom : camera.position.distanceTo(event.point) * 0.012
    return Math.min(Math.max(metres, 0.05), 3)
  }
  const locate = (event: ThreeEvent<PointerEvent | MouseEvent>): XY => {
    const site: XY = [event.point.x, event.point.y]
    const local = building ? toBuilding(building, site) : site
    return snap(local, { ...guides, from: points.at(-1), reach: reachOf(event), step: onSite ? 0.5 : 0.1 })
  }
  const show = (local: XY, atZ: number) => {
    const [x, y] = building ? toSite(building, local) : local
    const size = points.length > 0 ? `, ${distance(points.at(-1)!, local).toFixed(2)} m` : ""
    onPointer(`${x.toFixed(2)} m east, ${y.toFixed(2)} m north, ${atZ.toFixed(2)} m up${size}`)
  }
  const finish = (all: XY[]) => {
    setPoints([])
    actions.draw(tool, all)
  }
  const click = (event: ThreeEvent<MouseEvent>) => {
    if (event.delta > 4) return
    event.stopPropagation()
    if (tool === "select") return useStudio.getState().set({ selected: [] })
    if (tool === "window" || tool === "door") {
      // Walls are thin, above all in plan, so a click close to one counts.
      if (!building || !place?.storey) return
      const p = toBuilding(building, [event.point.x, event.point.y])
      const walls = place.storey.rooms.flatMap(edges).map((e) => ({ ...e, at: project(p, e.a, e.b) }))
      const gap = (e: (typeof walls)[number]) => distance(p, [e.a[0] + (e.b[0] - e.a[0]) * e.at, e.a[1] + (e.b[1] - e.a[1]) * e.at])
      const nearest = walls.toSorted((a, b) => gap(a) - gap(b))[0]
      if (nearest && gap(nearest) < reachOf(event)) actions.place(nearest.wall.id, nearest.at * nearest.length)
      return
    }
    const point = locate(event)
    const all = [...points, point]
    const last = site?.shape === "strip" ? points.at(-1) : points[0]
    if (freehand && points.length > 0 && distance(point, last!) < 0.3) {
      if (points.length >= freehand) finish(points)
    } else if (needs(tool) === all.length) finish(tool === "partition" || site ? all : rectangleBetween(all[0]!, all[1]!))
    else setPoints(all)
  }
  useEffect(() => {
    if (!freehand) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Enter" && points.length >= freehand) finish(points)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  })

  const drawing = tool !== "select" && tool !== "window" && tool !== "door"
  const preview = hover && points.length > 0 ? (needs(tool) === 2 && tool !== "partition" ? rectangleBetween(points[0]!, hover) : [...points, hover]) : points
  const closed = tool !== "partition" && site?.shape !== "strip" && preview.length > 2
  const center = building ? building.position : middle([[0, 0]])
  return (
    <>
      <mesh position={[center[0], center[1], z]} visible={false} onClick={click}
        onPointerMove={(event) => {
          const local = drawing ? locate(event) : building ? toBuilding(building, [event.point.x, event.point.y]) : ([event.point.x, event.point.y] as XY)
          show(local, z)
          if (drawing) setHover(local)
        }}
      >
        <planeGeometry args={[20000, 20000]} />
      </mesh>
      <group position={building ? [building.position[0], building.position[1], z] : [0, 0, 0]} rotation={[0, 0, ((building?.rotation_deg ?? 0) * Math.PI) / 180]}>
        {preview.length > 1 && (
          <Line points={(closed ? [...preview, preview[0]!] : preview).map(([x, y]) => [x, y, 0.12] as const)} color={SELECTED} lineWidth={2.5} depthTest={false} renderOrder={11} />
        )}
        {drawing && hover && (
          <mesh position={[hover[0], hover[1], 0.12]} scale={camera instanceof THREE.OrthographicCamera ? 4 / camera.zoom : 0.15} renderOrder={12}>
            <sphereGeometry args={[1, 12, 8]} />
            <meshBasicMaterial color={SELECTED} depthTest={false} />
          </mesh>
        )}
      </group>
    </>
  )
}

function SiteObjects({ library, canEdit }: Props) {
  const objects = useStudio((s) => s.scene.objects)
  const colors = useMemo(() => new Map(library.materials.map((m) => [m.id, m.color])), [library])
  return objects.map((object, i) => (
    <SiteMesh
      key={object.id}
      object={object}
      color={"material_id" in object ? (colors.get(object.material_id) ?? "#bbb") : TREE_COLOR}
      level={0.02 + (0.06 * (i + 1)) / objects.length} // later ones lie on top
      canEdit={canEdit}
    />
  ))
}

function SiteMesh({ object, color, level, canEdit }: { object: SiteObject; color: string; level: number; canEdit: boolean }) {
  const chosen = useStudio((s) => s.selected.includes(object.id))
  const tool = useStudio((s) => s.tool)
  const plan = useStudio((s) => s.view === "plan")
  const drag = useDrag(chosen && tool === "select" && canEdit, anchor(object), (to, key) =>
    useStudio.getState().change((s) => {
      const found = findObject(s, object.id)!
      moveObject(found, minus(to, anchor(found)))
    }, key),
  )
  const pick = (event: ThreeEvent<MouseEvent>) => {
    if (tool !== "select" || event.delta > 4) return
    event.stopPropagation()
    const { selected, set } = useStudio.getState()
    if (!event.shiftKey) set({ selected: [object.id] })
    else set({ selected: chosen ? selected.filter((x) => x !== object.id) : [...selected, object.id] })
  }
  const edge = chosen ? SELECTED : "#66777b"
  const paint = <meshStandardMaterial color={chosen ? "#d9826d" : color} />
  return (
    <group onClick={pick} {...drag}>
      {object.shape === "area" && <Flat points={object.points} level={level} color={chosen ? "#d9826d" : color} />}
      {object.shape === "area" && <Line points={[...object.points, object.points[0]!].map(([x, y]) => [x, y, level + 0.01] as const)} color={edge} lineWidth={chosen ? 2.5 : 1} raycast={() => null} />}
      {object.shape === "strip" && object.points.map((at, i) => {
        const next = object.points[i + 1]
        const tall = Math.max(object.height_m, 0.004)
        const bend = i > 0 && next // squares meet at a round corner, as in app/scene.py
        return (
          <group key={i} position={[at[0], at[1], object.height_m ? 0 : level]}>
            {next && (
              <group rotation={[0, 0, Math.atan2(next[1] - at[1], next[0] - at[0])]}>
                <mesh position={[distance(at, next) / 2, 0, tall / 2]} castShadow={object.height_m > 0} receiveShadow>
                  <boxGeometry args={[distance(at, next), object.width_m, tall]} />
                  {paint}
                </mesh>
              </group>
            )}
            {bend && (
              <mesh position={[0, 0, tall / 2]} rotation={[Math.PI / 2, 0, 0]} castShadow={object.height_m > 0} receiveShadow>
                <cylinderGeometry args={[object.width_m / 2, object.width_m / 2, tall, 24]} />
                {paint}
              </mesh>
            )}
          </group>
        )
      })}
      {object.shape === "tree" && (
        <group position={[object.position[0], object.position[1], 0]}>
          <mesh position={[0, 0, (object.crown_base_m + object.height_m) / 4]} rotation={[Math.PI / 2, 0, 0]}>
            <cylinderGeometry args={[object.crown_m * 0.03 + 0.03, object.crown_m * 0.04 + 0.04, (object.crown_base_m + object.height_m) / 2, 10]} />
            <meshStandardMaterial color="#7b6650" />
          </mesh>
          <mesh position={[0, 0, (object.crown_base_m + object.height_m) / 2]} scale={[object.crown_m / 2, object.crown_m / 2, (object.height_m - object.crown_base_m) / 2]} castShadow receiveShadow>
            <sphereGeometry args={[1, 24, 16]} />
            <meshStandardMaterial color={chosen ? "#d9826d" : color} transparent={plan} opacity={plan ? 0.6 : 1} />
          </mesh>
        </group>
      )}
      {object.shape === "block" && (
        <group position={[object.position[0], object.position[1], 0]} rotation={[0, 0, (object.rotation_deg * Math.PI) / 180]}>
          <mesh position={[0, 0, (object.height_m + object.clearance_m) / 2]} castShadow receiveShadow>
            <boxGeometry args={[object.length_m, object.width_m, object.height_m - object.clearance_m]} />
            {paint}
            <Edges color={edge} />
          </mesh>
          {object.clearance_m > 0 && [[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([i, j]) => (
            <mesh key={`${i}${j}`} position={[i! * (object.length_m / 2 - 0.08), j! * (object.width_m / 2 - 0.08), object.clearance_m / 2]}>
              <boxGeometry args={[0.1, 0.1, object.clearance_m]} />
              <meshStandardMaterial color="#8b9699" />
            </mesh>
          ))}
        </group>
      )}
      {chosen && canEdit && "points" in object && <Handles object={object} />}
    </group>
  )
}

function Flat({ points, level, color }: { points: XY[]; level: number; color: string }) {
  const geometry = useMemo(() => new THREE.ShapeGeometry(shapeOf(points)), [points])
  return (
    <mesh geometry={geometry} position={[0, 0, level]} receiveShadow>
      <meshStandardMaterial color={color} side={THREE.DoubleSide} />
    </mesh>
  )
}

/** The corners of a selected area, or the points of a selected line. */
function Handles({ object }: { object: Extract<SiteObject, { points: unknown }> }) {
  const camera = useThree((s) => s.camera)
  const drag = useRef<{ index: number; key: string } | null>(null)
  return object.points.map(([x, y], index) => (
    <mesh
      key={index}
      position={[x, y, 0.15]}
      scale={camera instanceof THREE.OrthographicCamera ? 7 / camera.zoom : 0.3}
      renderOrder={10}
      onPointerDown={(event) => {
        event.stopPropagation()
        ;(event.target as Element).setPointerCapture(event.pointerId)
        drag.current = { index, key: `drag-${event.timeStamp}` }
        useStudio.setState({ dragging: true })
      }}
      onPointerMove={(event) => {
        const hit = drag.current && event.ray.intersectPlane(new THREE.Plane(UP, 0), new THREE.Vector3())
        if (!hit || !drag.current) return
        event.stopPropagation()
        const to = snap([hit.x, hit.y], { points: [], lines: [], reach: 0, step: 0.25 })
        const { key } = drag.current
        useStudio.getState().change((s) => {
          const found = findObject(s, object.id)
          if (found && "points" in found) found.points[index] = to
        }, key)
      }}
      onPointerUp={(event) => {
        event.stopPropagation()
        drag.current = null
        useStudio.setState({ dragging: false, merging: null })
      }}
    >
      <sphereGeometry args={[1, 16, 12]} />
      <meshBasicMaterial color={SELECTED} depthTest={false} />
    </mesh>
  ))
}
