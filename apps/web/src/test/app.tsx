import { render } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { vi } from "vitest"
import { App } from "@/App"
import type { components } from "@/types/api"

type Schemas = components["schemas"]
type Reply = { status?: number; body?: unknown }
type Handler = Reply | ((body: unknown) => Reply)

export const ORG = "0199a000-0000-7000-8000-000000000001"
export const PROJECT = "0199a000-0000-7000-8000-000000000002"
const NOW = "2026-12-24T10:00:00Z"

export function me(role: Schemas["Role"] = "owner"): Schemas["MeOut"] {
  return {
    id: "0199a000-0000-7000-8000-000000000003",
    email: "asha@example.com",
    name: "Asha",
    email_verified: true,
    is_platform_admin: false,
    organizations: [{ id: ORG, name: "Patna Architects", role }],
  }
}

export function project(
  permissions: Schemas["Action"][] = ["view", "edit", "simulate", "create", "assign", "archive", "manage_members"],
  changes: Partial<Schemas["ProjectDetailOut"]> = {},
): Schemas["ProjectDetailOut"] {
  return {
    id: PROJECT,
    organization_id: ORG,
    name: "Riverside campus",
    type: "building_design",
    description: "Two blocks by the Ganga.",
    created_at: NOW,
    updated_at: NOW,
    archived_at: null,
    permissions,
    ...changes,
  }
}

export const NOTHING = { items: [], total: 0 }

/** Starts the whole app with a pretend server. Keys look like "GET /projects/1". Unlisted calls fail loudly. */
export function start(path: string, replies: Record<string, Handler>) {
  const calls: { key: string; body: unknown; search: URLSearchParams }[] = []
  vi.stubGlobal("fetch", async (request: Request) => {
    const { pathname, searchParams: search } = new URL(request.url)
    const key = `${request.method} ${pathname.replace("/api/v1", "")}`
    const json = request.headers.get("content-type")?.includes("json")
    const body: unknown = json ? await request.json() : undefined
    calls.push({ key, body, search })
    const handler = replies[key]
    if (!handler) throw new Error(`the test has no reply for ${key}`)
    const { status = 200, body: reply } = typeof handler === "function" ? handler(body) : handler
    return new Response(status === 204 ? null : JSON.stringify(reply), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  })
  const { unmount } = render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
  return { calls, user: userEvent.setup(), unmount }
}
