import { expect, test, type Page } from "@playwright/test"
import { api, newProject, PLOT, projectId, watchForProblems } from "./helpers"

type XY = [number, number]
type Surfaces = { surfaces: { id: string; kind: string; origin: number[]; cell_u: number; cell_v: number; nu: number; values: (number | null)[][] }[] }
type Jobs = { items: { id: string; status: string; design_revision: number }[] }

const TREE = { shape: "tree", kind: "tree", id: "tree-0001", name: "Neem", position: [-8, -4] as XY, height_m: 7, crown_m: 6, crown_base_m: 3, light_through: 0.03 }

async function openWithTree(page: Page) {
  await newProject(page)
  const project = projectId(page)
  await api(page, "PUT", `/projects/${project}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  const design = await api<{ id: string; scene: object }>(page, "POST", `/projects/${project}/designs`, { name: "Option A" })
  await api(page, "PUT", `/projects/${project}/designs/${design.id}`, { scene: { ...design.scene, objects: [TREE] }, base_revision: 1, note: "" })
  await page.goto(new URL(page.url()).pathname.split("/projects/")[0] + `/projects/${project}/designs/${design.id}`)
  await page.getByRole("button", { name: "Plan", exact: true }).click()
  await expect(page.getByRole("img", { name: "North arrow" })).toHaveCSS("transform", "matrix(1, 0, 0, 1, 0, 0)")
  return { project, design: design.id }
}

/** Where a place on the site is on the screen in plan view, worked out as viewport.tsx frames it. */
async function screenOf(page: Page, [x, y]: XY): Promise<XY> {
  const box = (await page.locator("canvas").boundingBox())!
  const { plot } = await page.evaluate(async () => {
    const [, , , , project, , design] = location.pathname.split("/")
    return (await (await fetch(`/api/v1/projects/${project}/designs/${design}/surroundings`)).json()) as { plot: { coordinates: [number, number][][] } }
  })
  const [xs, ys] = [plot.coordinates[0]!.map((p) => p[0]), plot.coordinates[0]!.map((p) => p[1])]
  const [w, e, s, n] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  const zoom = Math.min(box.width, box.height) / (Math.max(e - w, n - s) * 1.35)
  return [box.x + box.width / 2 + (x - (w + e) / 2) * zoom, box.y + box.height / 2 - (y - (s + n) / 2) * zoom]
}

/** How bright the 3D view is at a place on the ground, from 0 to 255. */
async function brightness(page: Page, at: XY) {
  const [x, y] = await screenOf(page, at)
  return page.evaluate(([x, y]) => {
    const canvas = document.querySelector("canvas")!
    const box = canvas.getBoundingClientRect()
    const copy = new OffscreenCanvas(1, 1).getContext("2d")!
    copy.drawImage(canvas, ((x! - box.x) * canvas.width) / box.width, ((y! - box.y) * canvas.height) / box.height, 1, 1, 0, 0, 1, 1)
    const [r, g, b] = copy.getImageData(0, 0, 1, 1).data
    return (r! + g! + b!) / 3
  }, [x, y])
}

async function dragTree(page: Page, from: XY, to: XY) {
  const [a, b] = [await screenOf(page, from), await screenOf(page, to)]
  await page.mouse.click(...a) // the first click selects it
  await page.mouse.move(...a)
  await page.mouse.down()
  await page.mouse.move(...b, { steps: 8 })
  await page.mouse.up()
}

test("moving a tree moves its shadow on screen", async ({ page }) => {
  const problems = watchForProblems(page)
  await openWithTree(page)
  await page.getByRole("button", { name: "Sun and shade" }).click()
  await page.getByLabel("Date").fill("2026-12-21")
  await page.getByRole("slider", { name: "Time of day" }).fill("703") // 11:43, when the sun is due south at 41°
  // The middle of the crown is 5 m up, so its shadow is 5 / tan 41° = 5.7 m to the north.
  const before: XY = [-8, 1.7]
  const after: XY = [4, 1.7]
  await expect.poll(async () => (await brightness(page, after)) - (await brightness(page, before))).toBeGreaterThan(25)
  await dragTree(page, [-8, -4], [4, -4])
  await expect.poll(async () => (await brightness(page, before)) - (await brightness(page, after))).toBeGreaterThan(25)
  expect(problems).toEqual([])
})

test("moving a tree changes the calculated hours of sun", async ({ page }) => {
  const problems = watchForProblems(page)
  const { project, design } = await openWithTree(page)
  await page.getByRole("button", { name: "Sun and shade" }).click()
  await page.getByLabel("Date").fill("2026-06-21")

  /** The middle of the ground cell with the least sun, once this version's result is on screen. */
  const darkest = async (revision: number): Promise<{ at: XY; hours: number; most: number }> => {
    await expect(page.getByRole("figure", { name: "Hours of direct sun" }).getByText(`from version ${revision} of`)).toBeVisible({ timeout: 30_000 })
    const { items } = await api<Jobs>(page, "GET", `/projects/${project}/simulations?design_id=${design}`)
    const job = items.find((j) => j.design_revision === revision && j.status === "completed")!
    const { surfaces } = await api<Surfaces>(page, "GET", `/projects/${project}/simulations/${job.id}/outputs/surfaces.json`)
    const ground = surfaces.find((s) => s.kind === "ground")!
    const values = ground.values[0]!.map((v) => v ?? Infinity)
    const hours = Math.min(...values)
    const i = values.indexOf(hours)
    const at: XY = [ground.origin[0]! + ((i % ground.nu) + 0.5) * ground.cell_u, ground.origin[1]! + (Math.floor(i / ground.nu) + 0.5) * ground.cell_v]
    return { at, hours, most: Math.max(...values.filter(Number.isFinite)) }
  }
  /** The June sun is almost overhead at noon in Patna, so the least sunny ground is under the crown. */
  const near = ([x, y]: XY, [u, v]: XY) => expect(Math.hypot(x - u, y - v)).toBeLessThan(2)

  await page.getByRole("button", { name: "Calculate", exact: true }).click()
  const first = await darkest(2)
  near(first.at, [-8, -4])
  expect(first.most).toBeGreaterThan(13)
  expect(first.hours).toBeLessThan(first.most - 4)

  await page.getByRole("button", { name: "Hide" }).click()
  await dragTree(page, [-8, -4], [6, 5])
  await page.getByRole("button", { name: "Save and calculate" }).click()
  const second = await darkest(3)
  near(second.at, [6, 5])
  expect(problems).toEqual([])

  // The first result is still there, and says that it is out of date.
  await page.getByRole("button", { name: /^Show.*version 2/ }).click()
  await expect(page.getByText("The design has changed since this was calculated.")).toBeVisible()
})
