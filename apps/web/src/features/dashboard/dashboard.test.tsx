import { screen, within } from "@testing-library/react"
import { expect, test } from "vitest"
import { me, ORG, start } from "@/test/app"

const board = {
  organization: { id: ORG, name: "Patna Architects", role: "owner" },
  projects_active: 3,
  projects_archived: 1,
  members: 4,
  storage_bytes: 1_572_864,
  simulations_completed: 7,
  stations: 4,
  stations_online: 3,
  pending_invitations: 2,
  recent_projects: [],
  recent_activity: [],
}

test("shows the real figures", async () => {
  start(`/o/${ORG}`, { "GET /auth/me": { body: me() }, [`GET /organizations/${ORG}/dashboard`]: { body: board } })
  expect((await screen.findByText("Active projects")).closest("div")).toHaveTextContent("3")
  expect(screen.getByText("Files stored").closest("div")).toHaveTextContent("1.5 MB")
  expect(screen.getByText("Pending invitations").closest("div")).toHaveTextContent("2")
  expect(screen.getByText("Simulations finished").closest("div")).toHaveTextContent("7")
  expect(screen.getByText("Stations online").closest("div")).toHaveTextContent("3 of 4")
})

test("features that don't exist yet show no numbers", async () => {
  start(`/o/${ORG}`, { "GET /auth/me": { body: me() }, [`GET /organizations/${ORG}/dashboard`]: { body: board } })
  const planned = await screen.findByRole("region", { name: "Not available yet" })
  expect(within(planned).getByText("Reports")).toBeVisible()
  expect(within(planned).queryByText("Simulations")).not.toBeInTheDocument()
  expect(within(planned).queryByText(/^\d+$/)).not.toBeInTheDocument()
})

test("people who can't create projects aren't offered to", async () => {
  const viewer = { ...board, pending_invitations: null, organization: { ...board.organization, role: "viewer" } }
  start(`/o/${ORG}`, {
    "GET /auth/me": { body: me("viewer") },
    [`GET /organizations/${ORG}/dashboard`]: { body: viewer },
  })
  await screen.findByText("Active projects")
  expect(screen.queryByRole("link", { name: /new project/i })).not.toBeInTheDocument()
  expect(screen.queryByText("Pending invitations")).not.toBeInTheDocument()
})
