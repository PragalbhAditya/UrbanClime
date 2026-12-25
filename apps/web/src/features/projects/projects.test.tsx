import { screen, waitFor } from "@testing-library/react"
import { expect, test } from "vitest"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"

const page = `/o/${ORG}/projects/${PROJECT}`
const details = {
  [`GET /projects/${PROJECT}/files`]: { body: NOTHING },
  [`GET /projects/${PROJECT}/designs`]: { body: NOTHING },
  [`GET /projects/${PROJECT}/devices`]: { body: NOTHING },
  [`GET /projects/${PROJECT}/site`]: { body: null },
  [`GET /projects/${PROJECT}/members`]: { body: NOTHING },
  [`GET /organizations/${ORG}/members`]: { body: NOTHING },
}

test("creating a project sends the form and opens the project", async () => {
  const { calls, user } = start(`/o/${ORG}/projects/new?type=urban_heat_study`, {
    "GET /auth/me": { body: me() },
    [`POST /organizations/${ORG}/projects`]: { status: 201, body: project() },
    [`GET /projects/${PROJECT}`]: { body: project() },
    ...details,
  })
  expect(await screen.findByRole("radio", { name: /urban heat study/i })).toBeChecked()
  await user.click(screen.getByRole("radio", { name: /new building design/i }))
  await user.type(screen.getByLabelText("Project name"), "Riverside campus")
  await user.click(screen.getByRole("button", { name: "Create project" }))

  expect(await screen.findByRole("heading", { name: "Riverside campus" })).toBeVisible()
  expect(calls.find((c) => c.key.startsWith("POST"))?.body).toEqual({
    name: "Riverside campus",
    type: "building_design",
    description: "",
  })
})

test("a refused project keeps what was typed and says why", async () => {
  const { user } = start(`/o/${ORG}/projects/new`, {
    "GET /auth/me": { body: me() },
    [`POST /organizations/${ORG}/projects`]: { status: 403, body: { detail: "Your role doesn't allow that." } },
  })
  await user.type(await screen.findByLabelText("Project name"), "Riverside campus")
  await user.click(screen.getByRole("button", { name: "Create project" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Your role doesn't allow that.")
  expect(screen.getByLabelText("Project name")).toHaveValue("Riverside campus")
})

test("viewers get no controls they can't use", async () => {
  start(page, { "GET /auth/me": { body: me("viewer") }, [`GET /projects/${PROJECT}`]: { body: project(["view"]) }, ...details })
  await screen.findByRole("heading", { name: "Riverside campus" })
  expect(await screen.findByText("No files yet")).toBeVisible()
  for (const name of [/edit/i, /archive/i, /upload/i, /add/i]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
  }
})

test("owners get every control", async () => {
  start(page, { "GET /auth/me": { body: me() }, [`GET /projects/${PROJECT}`]: { body: project() }, ...details })
  await screen.findByRole("heading", { name: "Riverside campus" })
  for (const name of ["Edit details", "Archive project", "Upload file"]) {
    expect(await screen.findByRole("button", { name })).toBeVisible()
  }
})

test("archived projects offer only restoring", async () => {
  const archived = project(undefined, { archived_at: "2026-12-24T10:00:00Z" })
  start(page, { "GET /auth/me": { body: me() }, [`GET /projects/${PROJECT}`]: { body: archived }, ...details })
  expect(await screen.findByRole("button", { name: "Restore project" })).toBeVisible()
  expect(screen.queryByRole("button", { name: "Edit details" })).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Upload file" })).not.toBeInTheDocument()
})

test("a failed load says so and can be retried", async () => {
  let broken = true
  const { user } = start(page, {
    "GET /auth/me": { body: me() },
    [`GET /projects/${PROJECT}`]: () =>
      broken ? { status: 500, body: { detail: "Something went wrong on our side. Try again." } } : { body: project() },
    ...details,
  })
  expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong on our side.")
  broken = false
  await user.click(screen.getByRole("button", { name: "Try again" }))
  await waitFor(() => expect(screen.getByRole("heading", { name: "Riverside campus" })).toBeVisible())
})
