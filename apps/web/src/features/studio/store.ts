import { produce } from "immer"
import { create } from "zustand"
import type { Scene, XY } from "./plan"
import type { SiteKind } from "./site"

export type Tool = "select" | "building" | "outline" | "room" | "partition" | "window" | "door" | SiteKind
export type View = "perspective" | "orthographic" | "plan"

const HISTORY = 100

type State = {
  scene: Scene
  past: Scene[]
  future: Scene[]
  merging: string | null
  dragging: boolean // the camera stays still meanwhile
  saved: Scene // what the server has
  revision: number
  selected: string[]
  storeyId: string | null // where rooms, walls and openings are edited
  tool: Tool
  view: View
  cutaway: boolean
  section: number | null // metres north of the middle where the model is cut open

  open: (scene: Scene, revision: number) => void
  replace: (scene: Scene) => void
  markSaved: (scene: Scene, revision: number) => void
  /** Apply a change. Changes in a row with the same `merge` key, like one drag, undo together. */
  change: <T>(edit: (draft: Scene) => T, merge?: string) => T
  undo: () => void
  redo: () => void
  set: (values: Partial<Pick<State, "selected" | "storeyId" | "tool" | "view" | "cutaway" | "section">>) => void
}

export const useStudio = create<State>((set, get) => ({
  scene: { schema_version: 1, origin: { longitude: 0, latitude: 0 }, buildings: [], objects: [] },
  past: [],
  future: [],
  merging: null,
  dragging: false,
  saved: { schema_version: 1, origin: { longitude: 0, latitude: 0 }, buildings: [], objects: [] },
  revision: 0,
  selected: [],
  storeyId: null,
  tool: "select",
  view: "perspective",
  cutaway: false,
  section: null,

  open: (scene, revision) =>
    set({
      scene, saved: scene, revision, past: [], future: [], merging: null, selected: [], tool: "select",
      storeyId: scene.buildings[0]?.storeys.find((s) => s.level === 0)?.id ?? scene.buildings[0]?.storeys[0]?.id ?? null,
    }), // prettier-ignore
  replace: (scene) => get().change((draft) => void Object.assign(draft, scene)),
  markSaved: (scene, revision) => set({ saved: scene, revision }),
  change: (edit, merge) => {
    const { scene, past, merging } = get()
    let result!: ReturnType<typeof edit>
    const next = produce(scene, (draft) => {
      result = edit(draft)
    })
    if (next !== scene) {
      const joined = merge !== undefined && merge === merging
      set({ scene: next, past: joined ? past : [...past, scene].slice(-HISTORY), future: [], merging: merge ?? null })
    }
    return result
  },
  undo: () => {
    const { past, scene, future } = get()
    const last = past.at(-1)
    if (last) set({ scene: last, past: past.slice(0, -1), future: [scene, ...future], merging: null })
  },
  redo: () => {
    const { past, scene, future } = get()
    const [next, ...rest] = future
    if (next) set({ scene: next, past: [...past, scene], future: rest, merging: null })
  },
  set: (values) => set(values),
}))

export type Study = "sun" | "daylight" | "heat" | "outdoor"

type SunState = {
  on: boolean // analysing, so the 3D view is lit by the real sun
  study: Study
  inside: boolean // the result shown is in rooms, so the building is opened up and the sun is put away
  focus: { object_id: string; points: XY[]; z: number }[] | null // what the camera looks at, instead of everything
  day: string // "2026-06-21", on the site's calendar
  weather: string // the year of weather, kept from one study to the next
  minute: number // after midnight, on the site's clocks
  playing: boolean
  awaited: string | null // shown as soon as it is finished
  shown: { job: string; frame: number; file?: string } | null
  opacity: number
  fitHour: boolean // colours span one hour's values instead of the whole day's
  hidden: string[] // kinds of surface that aren't drawn
}

/** What is being looked at. None of it is part of the design, so it is never saved or undone. */
export const useSun = create<SunState>(() => ({
  on: false, study: "sun", inside: false, focus: null, day: "", weather: "", minute: 12 * 60, playing: false, awaited: null, shown: null, opacity: 1, fitHour: false, hidden: [],
})) // prettier-ignore

/** Whether the 3D view shows the sun and its shadows. */
export const isLit = (s: SunState) => s.on && !s.inside
