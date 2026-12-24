import { expect, test, type Page } from "@playwright/test"
import { api, newProject, PLOT, projectId, watchForProblems } from "./helpers"

type Saved = { revision: number; scene: { objects: { kind: string; name: string; points?: [number, number][]; position?: [number, number] }[]; buildings: { rotation_deg: number; storeys: { name: string; rooms: { name: string; walls: { start: [number, number]; openings: { kind: string }[] }[] }[] }[] }[] } }

async function openStudio(page: Page) {
  await newProject(page)
  await api(page, "PUT", `/projects/${projectId(page)}/site`, { boundary: PLOT, origin: "drawn", base_revision: 0 })
  await page.reload()
  await page.getByRole("button", { name: "New design" }).click()
  await expect(page.getByRole("heading", { name: "Option A" })).toBeVisible()
  await expect(page.locator("canvas")).toBeVisible({ timeout: 15_000 })
}
/** Clicks only land in the right place once the plan's first frame is drawn, which also points the compass north. */
async function planView(page: Page) {
  await page.getByRole("button", { name: "Plan", exact: true }).click()
  await expect(page.getByRole("img", { name: "North arrow" })).toHaveCSS("transform", "matrix(1, 0, 0, 1, 0, 0)")
}
const design = (page: Page) => {
  const parts = new URL(page.url()).pathname.split("/")
  return api<Saved>(page, "GET", `/projects/${parts[4]}/designs/${parts[6]}`)
}
const areaOf = (walls: { start: [number, number] }[]) =>
  Math.abs(walls.reduce((sum, w, i) => {
    const [[x, y], [u, v]] = [w.start, walls[(i + 1) % walls.length]!.start]
    return sum + (x * v - u * y) / 2
  }, 0))

test("a building with several rooms can be drawn, saved and restored", async ({ page }) => {
  const problems = watchForProblems(page)
  await openStudio(page)
  await planView(page)
  const box = (await page.locator("canvas").boundingBox())!
  const click = async (x: number, y: number) => {
    const at = [box.x + box.width / 2 + x, box.y + box.height / 2 + y] as const
    await page.mouse.move(...at, { steps: 4 })
    await page.mouse.click(...at)
  }

  await page.getByRole("button", { name: "Building", exact: true }).click()
  await click(-130, -90)
  await click(130, 90)
  await expect(page.getByRole("region", { name: "Building 1" })).toBeVisible()

  // Divide it into three rooms.
  await page.getByRole("button", { name: "Partition" }).click()
  await click(0, -60)
  await click(0, 60)
  await click(30, 0)
  await click(100, 0)
  await expect(page.getByRole("region", { name: "Room 3" })).toBeVisible()

  // A window on the south wall and a door between two rooms.
  await page.getByRole("button", { name: "Window" }).click()
  await click(-65, 90)
  await expect(page.getByRole("region", { name: "Window" })).toBeVisible()
  await expect(page.getByRole("region", { name: "Window" }).getByText("south", { exact: true })).toBeVisible()
  await page.getByRole("button", { name: "Door" }).click()
  await click(0, -45)
  await expect(page.getByRole("region", { name: "Door" })).toBeVisible()

  // A second storey, and the whole building turned.
  await page.getByRole("button", { name: "Add a storey on Building 1" }).click()
  await page.getByLabel("Design tools").getByRole("button", { name: "Building 1", exact: true }).click()
  await page.getByLabel("Turned anticlockwise (°)").fill("20")
  await page.getByLabel("Turned anticlockwise (°)").press("Enter")
  await page.getByRole("button", { name: "Save design" }).click()
  await expect(page.getByRole("button", { name: "Version 2" })).toBeVisible()

  const saved = await design(page)
  const [building] = saved.scene.buildings
  expect(building!.storeys.map((s) => [s.name, s.rooms.length])).toEqual([["Ground floor", 3], ["Floor 1", 3]])
  expect(building!.rotation_deg).toBe(20)
  const ground = building!.storeys[0]!.rooms
  expect(ground.flatMap((r) => r.walls.flatMap((w) => w.openings.map((o) => o.kind))).sort()).toEqual(["door", "window"])
  const areas = ground.map((r) => areaOf(r.walls))
  const all = ground.flatMap((r) => r.walls.map((w) => w.start))
  const [xs, ys] = [all.map((p) => p[0]), all.map((p) => p[1])]
  const footprint = (Math.max(...xs) - Math.min(...xs)) * (Math.max(...ys) - Math.min(...ys))
  expect(areas.reduce((a, b) => a + b)).toBeCloseTo(footprint, 2) // three rooms fill it with no gap or overlap

  await page.reload()
  await expect(page.locator("canvas")).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText("This design")).toBeVisible()
  await expect(page.locator("dt", { hasText: "Rooms" }).locator("xpath=following-sibling::dd")).toHaveText("6")
  expect(await design(page)).toEqual(saved)

  // Change it, then go back to the version with three rooms on each floor.
  await page.getByLabel("Design tools").getByRole("button", { name: "Building 1", exact: true }).click()
  await page.keyboard.press("Delete")
  await expect(page.getByRole("region", { name: "Nothing built yet" })).toBeVisible()
  await page.getByRole("button", { name: "Save design" }).click()
  await page.getByRole("button", { name: "Version 3" }).click()
  await page.getByRole("listitem").filter({ hasText: "Version 2" }).getByRole("button", { name: "Open" }).click()
  await page.getByRole("button", { name: "Save design" }).click()
  await expect(page.getByRole("button", { name: "Version 4" })).toBeVisible()
  expect((await design(page)).scene).toEqual(saved.scene)
  expect(problems).toEqual([])
})

test("a building can be moved by dragging it, and undone in one step", async ({ page }) => {
  await openStudio(page)
  await page.getByText("Add by size").click()
  await page.getByRole("button", { name: "Add building" }).click()
  await planView(page)
  await expect(page.getByLabel("East (m)")).toHaveValue("0")
  const box = (await page.locator("canvas").boundingBox())!
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2]
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + 120, y - 60, { steps: 12 })
  await page.mouse.up()
  await expect.poll(async () => Number(await page.getByLabel("East (m)").inputValue())).toBeGreaterThan(3)
  expect(Number(await page.getByLabel("North (m)").inputValue())).toBeGreaterThan(1)
  await page.getByRole("button", { name: "Undo" }).click()
  await expect(page.getByLabel("East (m)")).toHaveValue("0")
})

test("a whole site can be designed, saved and reopened", async ({ page }) => {
  const problems = watchForProblems(page)
  await openStudio(page)
  await page.getByText("Add by size").click()
  await page.getByRole("button", { name: "Add building" }).click()
  await planView(page)
  const box = (await page.locator("canvas").boundingBox())!
  const at = (x: number, y: number) => [box.x + box.width / 2 + x, box.y + box.height / 2 + y] as const
  const draw = async (kind: string, ...points: [number, number][]) => {
    await page.getByRole("button", { name: kind, exact: true }).click()
    for (const [x, y] of points) {
      await page.mouse.move(...at(x, y), { steps: 3 })
      await page.mouse.click(...at(x, y))
    }
    if (points.length > 1) await page.keyboard.press("Enter")
    await expect(page.getByRole("region", { name: `${kind} ` })).toBeVisible()
  }

  await page.getByRole("button", { name: "Site", exact: true }).click()
  await draw("Road", [-150, 120], [60, 120], [150, 150])
  await draw("Lawn", [-150, -110], [-70, -110], [-70, 40], [-150, 40])
  await draw("Parking", [90, 0], [150, 0], [150, 80], [90, 80])
  await draw("Boundary wall", [-160, -120], [160, -120])
  await draw("Solar carport", [120, 40])
  await page.getByRole("button", { name: "Tree", exact: true }).click()
  for (const x of [-140, -110, -80]) await page.mouse.click(...at(x, 80))
  await expect(page.getByRole("region", { name: "Tree 3" })).toBeVisible()

  // Drag a corner of the lawn, then undo and redo it.
  await page.getByRole("button", { name: /^Lawn 1/ }).click()
  await page.mouse.move(...at(-70, 40))
  await page.mouse.down()
  await page.mouse.move(...at(-90, 20), { steps: 8 })
  await page.mouse.up()
  const covered = page.getByRole("region", { name: "Lawn 1" }).locator("dt", { hasText: "Ground covered" }).locator("xpath=following-sibling::dd")
  const after = await covered.textContent()
  await page.getByRole("button", { name: "Undo" }).click()
  await expect(covered).not.toHaveText(after!)
  await page.getByRole("button", { name: "Redo" }).click()
  await expect(covered).toHaveText(after!)

  await page.getByRole("button", { name: "Save design" }).click()
  await expect(page.getByRole("button", { name: "Version 2" })).toBeVisible()
  const saved = await design(page)
  expect(saved.scene.objects.map((o) => o.kind)).toEqual(["road", "lawn", "parking", "boundary_wall", "solar_carport", "tree", "tree", "tree"])
  await page.reload()
  await expect(page.locator("canvas")).toBeVisible({ timeout: 15_000 })
  await expect(page.locator("dt", { hasText: "Trees" }).locator("xpath=following-sibling::dd")).toHaveText("3")
  expect(await design(page)).toEqual(saved)
  expect(problems).toEqual([])
})
