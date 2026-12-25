import { screen, waitFor, within } from "@testing-library/react"
import { expect, test } from "vitest"
import type { Schemas } from "@/services/api"
import { me, ORG, project, PROJECT, start } from "@/test/app"

const [A, B, C] = ["a", "b", "c"].map((n) => `0199a000-0000-7000-8000-0000000000${n}1`) as [string, string, string]
const REPORT = "0199a000-0000-7000-8000-0000000000e1"
const page = `/o/${ORG}/projects/${PROJECT}/reports`
const api = `/projects/${PROJECT}/reports`

const design = (id: string, name: string, archived_at: string | null = null) => ({
  id, project_id: PROJECT, name, revision: 2, note: "", saved_by: null, saved_at: "2026-12-25T00:00:00Z", created_at: `2026-12-2${id === A ? 1 : 2}T00:00:00Z`, archived_at,
}) // prettier-ignore
const run = (design_id: string, state: Schemas["ComparedRunOut"]["state"]): Schemas["ComparedRunOut"] => ({ design_id, state, job_id: null, revision: null, finished_at: null, differs: [] })
const study = (key: Schemas["ComparedStudyOut"]["study"], title: string, a: Schemas["ComparedRunOut"]["state"], b: Schemas["ComparedRunOut"]["state"]): Schemas["ComparedStudyOut"] => ({
  study: key, title, runs: [run(A, a), run(B, b)], like: null, again: false, settings: {}, engine_name: "", engine_version: "", validation: "unvalidated",
}) // prettier-ignore
const compared = {
  designs: [], measures: [], goals: [], settings: {},
  studies: [study("energy", "Heat in rooms", "used", "used"), study("daylight", "Daylight through a year", "used", "older_version"), study("outdoor", "Heat outdoors", "running", "none"), study("solar", "Sun and shadows", "used", "other_conditions")],
} // prettier-ignore

const report = (changes: Partial<Schemas["ReportOut"]> = {}): Schemas["ReportOut"] => ({
  id: REPORT, project_id: PROJECT, title: "Riverside campus", engine: "report", status: "completed", progress: 1, engine_name: "UrbanClime report", engine_version: "1.0", validation: "unvalidated",
  settings: { title: "Riverside campus", prepared_for: "Ravi", parts: ["site", "climate"], designs: [{ id: A, name: "Option A", revision: 1 }, { id: B, name: "Option B", revision: 2 }] },
  assumptions: [], warnings: ["Heat outdoors was not calculated for Option B."], summary: { pages: 24, findings: ["Option B needs the least electricity."] } as unknown as Record<string, never>,
  error: null, retry_of: null, asked_by: "Asha", created_at: "2026-12-25T10:00:00Z", started_at: "2026-12-25T10:00:01Z", finished_at: "2026-12-25T10:00:02Z",
  outputs: [{ name: "data.zip", size_bytes: 20_480, sha256: "cd" }, { name: "input.json", size_bytes: 9_000, sha256: "ef" }, { name: "report.pdf", size_bytes: 2_097_152, sha256: "ab" }], ...changes,
}) // prettier-ignore

const replies = (items: Schemas["ReportOut"][], permissions?: Schemas["Action"][], working = true) => ({
  "GET /auth/me": { body: me() },
  [`GET /projects/${PROJECT}`]: { body: project(permissions) },
  [`GET /projects/${PROJECT}/designs`]: { body: { items: [design(B, "Option B"), design(A, "Option A"), design(C, "Old idea", "2026-12-24T00:00:00Z")], total: 3 } },
  [`GET /projects/${PROJECT}/comparison`]: { body: compared as unknown },
  [`GET ${api}`]: { body: { items, total: items.length, working } },
})

test("a finished report can be downloaded, and says what it found and leaves out", async () => {
  start(page, replies([report()]))
  const card = await screen.findByRole("article", { name: "Riverside campus" })
  expect(card).toHaveTextContent("Option A (version 1) and Option B (version 2)")
  expect(card).toHaveTextContent("24 pages")
  expect(within(card).getAllByRole("link").map((a) => a.textContent)).toEqual(["Download PDF, 2 MB", "Download data, 20 KB"])
  expect(within(card).getByRole("link", { name: "Download PDF, 2 MB" })).toHaveAttribute("href", `/api/v1${api}/${REPORT}/download/report.pdf`)
  expect(within(card).getByRole("link", { name: "Download data, 20 KB" })).toHaveAttribute("href", `/api/v1${api}/${REPORT}/download/data.zip`)
  expect(card).toHaveTextContent("Option B needs the least electricity.")
  expect(card).toHaveTextContent("Heat outdoors was not calculated for Option B.")
})

test("the form shows which results go in, before anything is written", async () => {
  const { user, calls } = start(`${page}?new`, { ...replies([]), [`POST ${api}`]: { status: 201, body: report({ status: "queued", outputs: [] }) } })
  expect(await screen.findByLabelText("Title")).toHaveValue("Riverside campus")
  expect(screen.queryByRole("checkbox", { name: "Old idea" })).not.toBeInTheDocument()
  const inside = await screen.findByRole("table", { name: "Results that go in" })
  const row = (name: string) => within(inside).getByRole("row", { name: new RegExp(name) })
  expect(row("Heat in rooms")).toHaveTextContent("Goes inGoes in")
  expect(row("Daylight through a year")).toHaveTextContent("Left out: an older version")
  expect(row("Heat outdoors")).toHaveTextContent("Still running")
  expect(row("Heat outdoors")).toHaveTextContent("Not calculated")
  expect(row("Sun and shadows")).toHaveTextContent("Shown, not compared")
  await user.type(screen.getByLabelText("Prepared for"), "Ravi")
  await user.type(screen.getByLabelText("Introduction"), "Two options.")
  await user.click(screen.getByRole("checkbox", { name: "Site" }))
  await user.click(screen.getByRole("button", { name: "Make the report" }))
  await waitFor(() => expect(calls.find((c) => c.key === `POST ${api}`)?.body).toEqual({
    title: "Riverside campus", prepared_for: "Ravi", introduction: "Two options.", design_ids: [A, B], parts: ["architecture", "climate", "comparison"],
  })) // prettier-ignore
})

test("results older than the plot are pointed out", async () => {
  const old = { ...compared, studies: compared.studies.slice(0, 1).map((s) => ({ ...s, again: true })) }
  start(`${page}?new`, { ...replies([]), [`GET /projects/${PROJECT}/comparison`]: { body: old as unknown } })
  expect(await screen.findByText(/Heat in rooms was calculated before the plot or its surroundings last changed/)).toBeVisible()
  expect(screen.getByRole("link", { name: "run the studies on the comparison page" })).toBeVisible()
})

test("one design can't be compared, and the main design comes first", async () => {
  const { user, calls } = start(`${page}?new`, { ...replies([]), [`POST ${api}`]: { status: 201, body: report() } })
  await user.selectOptions(await screen.findByLabelText("Main design"), "Option B")
  await user.click(screen.getByRole("checkbox", { name: "Option A" }))
  expect(screen.getByRole("checkbox", { name: "Comparison of designs" })).toBeDisabled()
  expect(screen.getByRole("checkbox", { name: "Comparison of designs" })).not.toBeChecked()
  await user.click(screen.getByRole("checkbox", { name: "Option A" }))
  expect(screen.getByRole("checkbox", { name: "Comparison of designs" })).toBeChecked()
  await user.click(screen.getByRole("button", { name: "Make the report" }))
  await waitFor(() => expect(calls.find((c) => c.key === `POST ${api}`)?.body).toMatchObject({ design_ids: [B, A] }))
})

test("a report that is being written shows its progress, and why it waits", async () => {
  start(page, replies([report({ status: "queued", progress: 0.1, outputs: [], warnings: [], summary: {} })], undefined, false))
  const card = await screen.findByRole("article", { name: "Riverside campus" })
  expect(within(card).getByRole("status")).toHaveTextContent("Waiting")
  expect(card).toHaveTextContent("The program that writes reports isn't running")
  expect(within(card).getByRole("button", { name: "Cancel" })).toBeVisible()
  expect(within(card).queryByRole("link", { name: /Download/ })).not.toBeInTheDocument()
})

test("a failed report says why and can be made again", async () => {
  const again = `POST ${api}/${REPORT}/retry`
  const { user, calls } = start(page, { ...replies([report({ status: "failed", error: "It took too long.", outputs: [], warnings: [], summary: {} })]), [again]: { status: 201, body: report() } })
  const card = await screen.findByRole("article", { name: "Riverside campus" })
  expect(card).toHaveTextContent("It took too long.")
  await user.click(within(card).getByRole("button", { name: "Make again" }))
  await waitFor(() => expect(calls.some((c) => c.key === again)).toBe(true))
})

test("viewers can download but not make reports", async () => {
  start(page, replies([report()], ["view"]))
  await screen.findByRole("link", { name: /Download PDF/ })
  expect(screen.queryByRole("link", { name: "New report" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Make again" })).not.toBeInTheDocument()
})

test("nothing is made in an archived project", async () => {
  const over = { ...project(), archived_at: "2026-12-25T00:00:00Z" }
  start(`${page}?new`, { ...replies([report({ status: "failed", outputs: [] })]), [`GET /projects/${PROJECT}`]: { body: over } })
  expect(await screen.findByRole("article", { name: "Riverside campus" })).toBeVisible()
  for (const name of ["Make again", "Make the report"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: "New report" })).not.toBeInTheDocument()
})

test("a project without designs is told what to do first", async () => {
  start(`${page}?new`, { ...replies([]), [`GET /projects/${PROJECT}/designs`]: { body: { items: [], total: 0 } } })
  expect(await screen.findByText("No designs yet")).toBeVisible()
  expect(screen.queryByRole("button", { name: "Make the report" })).not.toBeInTheDocument()
})
