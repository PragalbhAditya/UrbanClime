import { screen, waitFor, within } from "@testing-library/react"
import { expect, test, vi } from "vitest"
import house from "../../../../../services/api/tests/data/house.json"
import type { Schemas } from "@/services/api"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"
import type { XY } from "./plan"
import { SITE_KINDS } from "./site"
import type { Actions } from "./viewport"

// jsdom has no WebGL. This stands in for the 3D view; the real one is tested in e2e/studio.spec.ts.
vi.mock("./viewport", () => ({
  default: ({ actions }: { actions: Actions }) => {
    const box: XY[] = [[-5, -4], [5, -4], [5, 4], [-5, 4]]
    return (
      <div data-testid="viewport">
        <button onClick={() => actions.draw("building", box)}>draw building</button>
        <button onClick={() => actions.draw("partition", [[0, -3], [0, 3]])}>draw partition</button>
        <button onClick={() => actions.draw("outline", [[0, 0], [5, 0], [0, 5], [5, 5]])}>draw crossed</button>
      </div>
    )
  },
}))

const DESIGN = "0199a000-0000-7000-8000-0000000000d1"
const BASE = `/projects/${PROJECT}/designs/${DESIGN}`
const ids = house.scene.buildings[0]!.storeys[0]!.rooms[0]!
const wall = ids.walls[0]!
const construction = (id: string, name: string, kind: string): Schemas["LibraryOut"]["constructions"][number] => ({
  id, name, kind, layers: [], u_value: 2, shgc: kind === "glazing" ? 0.8 : null, visible_transmittance: kind === "glazing" ? 0.9 : null,
  source: "A source", color: "#aaaaaa", built_in: true,
})
const LIBRARY = (): Schemas["LibraryOut"] => ({
  surfaces,
  hours: {},
  materials: [],
  constructions: [
    construction(wall.construction_id, "Brick wall", "opaque"), construction(ids.floor_construction_id, "Tiled floor", "opaque"),
    construction(ids.roof_construction_id, "Concrete roof", "opaque"), construction(wall.openings[0]!.construction_id, "Clear glass", "glazing"),
    construction(ids.walls[1]!.openings[0]!.construction_id, "Timber door", "opaque"),
  ],
  defaults: {
    wall: wall.construction_id, floor: ids.floor_construction_id, roof: ids.roof_construction_id,
    window: wall.openings[0]!.construction_id, door: ids.walls[1]!.openings[0]!.construction_id,
  },
})
const design = (scene: unknown, revision = 1) => ({
  id: DESIGN, project_id: PROJECT, name: "Option A", revision, note: "", saved_by: "Asha", saved_at: "2026-12-24T10:00:00Z",
  created_at: "2026-12-24T10:00:00Z", archived_at: null, scene,
})
const EMPTY = { ...house.scene, buildings: [] }
const surfaces = Object.fromEntries(SITE_KINDS.map(({ kind }) => [kind, "0199a000-0000-7000-8000-00000000aaaa"]))

function open(scene: unknown, replies: Parameters<typeof start>[1] = {}, permissions?: Schemas["Action"][], search = "") {
  return start(`/o/${ORG}/projects/${PROJECT}/designs/${DESIGN}${search}`, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: { body: project(permissions) },
    [`GET ${BASE}`]: { body: design(scene) },
    [`GET ${BASE}/surroundings`]: { body: { plot: null, features: [], time_zone: "Asia/Kolkata" } },
    [`GET ${BASE}/revisions`]: { body: NOTHING },
    [`GET /organizations/${ORG}/library`]: { body: LIBRARY() },
    ...replies,
  })
}

test("a drawn building is divided, renamed and saved from the version it started from", async () => {
  const { calls, user } = open(EMPTY, { [`PUT ${BASE}`]: { body: design(EMPTY, 2) } })
  await user.click(await screen.findByText("draw building"))
  expect(await screen.findByRole("region", { name: "Building 1" })).toBeVisible()
  expect(screen.getByText("80 m²")).toBeVisible()
  await user.click(screen.getByText("draw partition"))
  expect(screen.getAllByText("40 m²")).toHaveLength(1)
  const name = screen.getByLabelText("Name")
  await user.clear(name)
  await user.type(name, "Classroom 1{Enter}")
  await user.click(screen.getByRole("button", { name: "Save design" }))
  await waitFor(() => expect(screen.getByRole("button", { name: "Saved" })).toBeDisabled())
  const sent = calls.find((c) => c.key === `PUT ${BASE}`)!.body as Schemas["SceneIn"]
  expect(sent.base_revision).toBe(1)
  expect(sent.scene.buildings![0]!.storeys[0]!.rooms.map((r) => r.name).sort()).toEqual(["Classroom 1", "Room 1"])
})

test("a tree is added and sized without drawing, and saved", async () => {
  const { calls, user } = open(EMPTY, { [`PUT ${BASE}`]: { body: design(EMPTY, 2) } })
  await user.click(await screen.findByRole("button", { name: "Site" }))
  await user.click(screen.getByRole("button", { name: "Tree" }))
  await user.click(screen.getByRole("button", { name: "Add one in the middle" }))
  const panel = within(await screen.findByRole("region", { name: "Tree 1" }))
  const height = panel.getByLabelText("Height (m)")
  await user.clear(height)
  await user.type(height, "1{Enter}")
  expect(height).toHaveValue("2.1") // its crown starts at 2 m
  await user.clear(panel.getByLabelText("Sunlight through crown (%)"))
  await user.type(panel.getByLabelText("Sunlight through crown (%)"), "20{Enter}")
  await user.click(screen.getByRole("button", { name: "Save design" }))
  await waitFor(() => expect(calls.some((c) => c.key === `PUT ${BASE}`)).toBe(true))
  const { scene } = calls.find((c) => c.key === `PUT ${BASE}`)!.body as Schemas["SceneIn"]
  expect(scene.objects).toMatchObject([{ kind: "tree", height_m: 2.1, light_through: 0.2 }])
})

test("a link can point at parts of a design", async () => {
  open(house.scene, {}, undefined, `?select=no-longer-there,${wall.openings[0]!.id},${ids.id}`)
  expect(await screen.findByRole("region", { name: "2 things selected" })).toBeVisible()
})

test("undo and redo work from buttons and keys, but not while typing", async () => {
  const { user } = open(EMPTY)
  await user.click(await screen.findByText("draw building"))
  await user.keyboard("{Meta>}z{/Meta}")
  expect(screen.getByRole("region", { name: "Nothing built yet" })).toBeVisible()
  await user.click(screen.getByRole("button", { name: "Redo" }))
  await user.click(screen.getByRole("button", { name: "Building 1" }))
  await user.type(screen.getByLabelText("Name"), "bdr")
  expect(screen.getByRole("button", { name: "Select" })).toHaveAttribute("aria-pressed", "true")
})

test("an outline that crosses itself is refused with a reason", async () => {
  const { user } = open(EMPTY)
  await user.click(await screen.findByText("draw crossed"))
  expect(await screen.findByText("The outline crosses itself. Draw it again.")).toBeVisible()
  expect(screen.getByRole("region", { name: "Nothing built yet" })).toBeVisible()
})

test("a window's numbers are kept inside its wall", async () => {
  const { user } = open(house.scene)
  // Every part can be reached with buttons alone, without touching the 3D view.
  await user.click(await screen.findByRole("button", { name: /^Ground floor/ }))
  await user.click(screen.getByRole("button", { name: /^Living room/ }))
  await user.click(screen.getByText("4 walls"))
  await user.click(screen.getByRole("button", { name: /^Faces south-east/ }))
  await user.click(screen.getByRole("button", { name: /^Window ?2.00/ }))
  const width = within(await screen.findByRole("region", { name: "Window" })).getByLabelText("Width (m)")
  await user.clear(width)
  await user.type(width, "99{Enter}")
  expect(width).toHaveValue("4") // the wall is 5 m and the window starts at 1 m
  await user.clear(width)
  await user.type(width, "abc{Enter}")
  expect(width).toHaveValue("4")
})

test("the server's reason is shown and nothing is lost when a save is refused", async () => {
  const { user } = open(EMPTY, { [`PUT ${BASE}`]: { status: 409, body: { detail: "Someone else saved this design." } } })
  await user.click(await screen.findByText("draw building"))
  await user.click(screen.getByRole("button", { name: "Save design" }))
  expect(await screen.findByText("Someone else saved this design.")).toBeVisible()
  expect(screen.getByRole("button", { name: "Save design" })).toBeEnabled()
  expect(screen.getByRole("region", { name: "Building 1" })).toBeVisible()
})

test("people who can only view see the design but can't change it", async () => {
  const { user } = open(house.scene, {}, ["view"])
  await user.click(await screen.findByRole("button", { name: "House" }))
  expect(within(screen.getByRole("region", { name: "House" })).getByLabelText("Name")).toBeDisabled()
  for (const name of ["Save design", "Undo", "Window", "Add building"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  }
  await user.keyboard("{Delete}")
  expect(screen.getByRole("button", { name: "House" })).toBeVisible()
})
