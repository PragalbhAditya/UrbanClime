import { useEffect, useMemo, useRef } from "react"
import * as THREE from "three"
import { sunAt, wallTime } from "@/lib/sun"
import { elevations, find } from "./model"
import { corners, toSite, type XY } from "./plan"
import { along, colorAt, paint, valueAt, type Grid, type Result } from "./results"
import { useStudio, useSun } from "./store"

const rad = (degrees: number) => (degrees * Math.PI) / 180

/** Lights the model from where the sun really is, with shadows. A picture only: results come from the engine. */
export function SunLight({ zone, fit }: { zone: string; fit: { center: XY; size: number } }) {
  const { day, minute } = useSun()
  const { latitude, longitude } = useStudio((s) => s.scene.origin)
  const light = useRef<THREE.DirectionalLight>(null)
  const { altitude, azimuth } = sunAt(wallTime(day, minute, zone), latitude, longitude)
  const [x, y] = fit.center
  const reach = fit.size * 0.8 + 30
  const away = reach * 5 // far enough that a low sun still sees everything that casts a shadow
  const flat = Math.cos(rad(altitude)) * away
  useEffect(() => {
    light.current!.target.position.set(x, y, 0)
    light.current!.target.updateMatrixWorld()
  }, [x, y])
  const up = altitude > 0
  return (
    <>
      <hemisphereLight args={["#ffffff", "#b9c4c0", up ? 1.3 : 0.7]} up={[0, 0, 1]} />
      <directionalLight
        ref={light}
        castShadow
        color="#fff3d9"
        intensity={up ? 3 : 0}
        position={[x + flat * Math.sin(rad(azimuth)), y + flat * Math.cos(rad(azimuth)), Math.sin(rad(altitude)) * away]}
        shadow-mapSize={[4096, 4096]}
        shadow-bias={-0.0003}
        shadow-normalBias={0.04}
      >
        <orthographicCamera attach="shadow-camera" args={[-reach, reach, reach, -reach, 1, away * 2]} />
      </directionalLight>
      {/* Shows shadows that fall beyond the plot. */}
      <mesh position={[x, y, -0.02]} receiveShadow raycast={() => null}>
        <planeGeometry args={[reach * 4, reach * 4]} />
        <shadowMaterial opacity={0.28} />
      </mesh>
    </>
  )
}

/** A result's coloured cells, laid just off the surfaces they belong to. */
export function ResultSurfaces({ result, onPointer }: { result: Result; onPointer: (text: string) => void }) {
  return (
    <>
      {result.grids.map((grid) => <GridMesh key={grid.id} grid={grid} result={result} onPointer={onPointer} />)}
      {result.rooms.map((room) => <RoomMesh key={room.id} room={room} result={result} onPointer={onPointer} />)}
    </>
  )
}

/** A room's floor in one even colour, because its result is one number. */
function RoomMesh({ room, result, onPointer }: { room: Result["rooms"][number]; result: Result; onPointer: (text: string) => void }) {
  const scene = useStudio((s) => s.scene)
  const selecting = useStudio((s) => s.tool === "select" && !s.dragging)
  const { geometry, z } = useMemo(() => {
    const { building, storey, room: found } = find(scene, room.id) ?? {} // it may have been deleted since
    if (!building || !storey || !found) return { geometry: undefined, z: 0 }
    const outline = corners(found).map((p) => new THREE.Vector2(...toSite(building, p)))
    return { geometry: new THREE.ShapeGeometry(new THREE.Shape(outline)), z: elevations(building).get(storey.id)! }
  }, [scene, room.id])
  useEffect(() => () => geometry?.dispose(), [geometry])
  if (!geometry) return null
  const [r, g, b] = colorAt(result.scale.ramp, along(result.scale.stops, room.value))
  return (
    <mesh geometry={geometry} position={[0, 0, z + 0.03]}
      onPointerMove={selecting ? (event) => (event.stopPropagation(), onPointer(`${result.read(room.value)}, ${room.name}`)) : undefined}
    >
      <meshBasicMaterial color={`rgb(${r}, ${g}, ${b})`} transparent opacity={result.opacity} toneMapped={false} depthWrite={false} side={THREE.DoubleSide} />
    </mesh>
  )
}

function GridMesh({ grid, result, onPointer }: { grid: Grid; result: Result; onPointer: (text: string) => void }) {
  const { frame, scale, opacity, read } = result
  const selecting = useStudio((s) => s.tool === "select" && !s.dragging)
  const texture = useMemo(() => {
    const made = new THREE.DataTexture(paint(grid, frame, scale), grid.nu, grid.nv)
    made.colorSpace = THREE.SRGBColorSpace
    made.needsUpdate = true
    return made
  }, [grid, frame, scale])
  useEffect(() => () => texture.dispose(), [texture])
  const { width, height, position, quaternion } = useMemo(() => {
    const [u, v] = [new THREE.Vector3(...(grid.u as [number, number, number])), new THREE.Vector3(...(grid.v as [number, number, number]))]
    const out = new THREE.Vector3().crossVectors(u, v)
    const [width, height] = [grid.nu * grid.cell_u, grid.nv * grid.cell_v]
    const position = new THREE.Vector3(...(grid.origin as [number, number, number]))
      .addScaledVector(u, width / 2)
      .addScaledVector(v, height / 2)
      .addScaledVector(out, grid.kind === "ground" ? 0.1 : 0.03) // clear of lawns, paths and the wall itself
    return { width, height, position, quaternion: new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(u, v, out)) }
  }, [grid])
  return (
    <mesh
      position={position}
      quaternion={quaternion}
      onPointerMove={
        selecting
          ? (event) => {
              const value = event.uv && valueAt(grid, frame, event.uv.x, event.uv.y)
              if (value == null) return
              event.stopPropagation()
              onPointer(`${read(value)}, ${grid.name}`)
            }
          : undefined
      }
    >
      <planeGeometry args={[width, height]} />
      <meshBasicMaterial map={texture} transparent opacity={opacity} toneMapped={false} depthWrite={false} polygonOffset polygonOffsetFactor={-2} polygonOffsetUnits={-2} />
    </mesh>
  )
}
