import { screen, waitFor, within } from "@testing-library/react"
import { expect, test } from "vitest"
import type { Schemas } from "@/services/api"
import { me, ORG, start } from "@/test/app"
import { cost, limit } from "./billing"

const [FREE, STUDIO] = ["0199a000-0000-7000-8000-0000000000f1", "0199a000-0000-7000-8000-0000000000f2"] as const
const page = `/o/${ORG}/subscription`
const api = `/organizations/${ORG}/subscription`
const customer = `/admin/organizations/${ORG}`

const plan = (id: string, name: string, changes: Partial<Schemas["PlanOut"]> = {}): Schemas["PlanOut"] => ({
  id, name, description: "", price: "0.00", currency: "INR", interval: "month", max_members: 1, max_projects: 2, max_runs_a_month: 20, max_storage_mb: 100, ...changes,
}) // prettier-ignore
const free = plan(FREE, "Free")
const studio = plan(STUDIO, "Studio", { price: "4999.00", max_members: 5, max_projects: null, max_runs_a_month: null, max_storage_mb: 10240 })
const managed = (p: Schemas["PlanOut"], changes: Partial<Schemas["ManagedPlanOut"]> = {}): Schemas["ManagedPlanOut"] => ({ ...p, is_default: false, retired: false, customers: 0, ...changes })
const invoice: Schemas["BillingRecordOut"] = { id: "r1", kind: "invoice", number: "UC-1", amount: "4999.00", currency: "INR", issued_on: "2026-12-01", due_on: "2026-12-15", note: "December", void_reason: null }

const subscription = (changes: Partial<Schemas["SubscriptionOut"]> = {}): Schemas["SubscriptionOut"] => ({
  plan: free, ends_on: null, ended: false, ended_plan: null, requested: null, usage: { members: 1, projects: 1, runs_this_month: 20, storage_bytes: 52_428_800 },
  offered: [free, studio], records: [], balance: [], ...changes,
}) // prettier-ignore

test("money and limits are written for people", () => {
  expect(cost(studio)).toBe("₹4,999 a month")
  expect(cost({ ...studio, price: "120.50", currency: "USD", interval: "year" })).toBe("$120.50 a year")
  expect(cost(free)).toBe("Free of charge")
  expect(limit(null)).toBe("No limit")
  expect(limit(0)).toBe("0")
})

test("the plan is shown with what is used of it", async () => {
  start(page, { "GET /auth/me": { body: me() }, [`GET ${api}`]: { body: subscription() } })
  const now = await screen.findByRole("region", { name: "Free" })
  expect(within(now).getByText("Active projects").closest("div")).toHaveTextContent("1 of 2")
  expect(within(now).getByText("Files").closest("div")).toHaveTextContent("50 MB of 100 MB")
  const runs = within(now).getByText("Simulations this month").closest("div")!
  expect(runs).toHaveTextContent("20 of 20")
  expect(within(runs).getByRole("meter")).toHaveAttribute("aria-valuenow", "20")
  expect(runs).toHaveTextContent("Nothing left")
  expect(screen.getByRole("link", { name: "Subscription" })).toBeVisible()
})

test("without a plan nothing is limited, and it says so", async () => {
  start(page, { "GET /auth/me": { body: me() }, [`GET ${api}`]: { body: subscription({ plan: null, offered: [] }) } })
  const now = await screen.findByRole("region", { name: "No plan" })
  expect(now).toHaveTextContent("Nothing is limited")
  expect(within(now).queryByRole("meter")).not.toBeInTheDocument()
  expect(screen.queryByRole("table", { name: "Plans" })).not.toBeInTheDocument()
})

test("another plan can be asked for, and the request withdrawn", async () => {
  let requested: Schemas["PlanOut"] | null = null
  const { user, calls } = start(page, {
    "GET /auth/me": { body: me() },
    [`GET ${api}`]: () => ({ body: subscription({ requested }) }),
    [`POST ${api}/request`]: () => ((requested = studio), { body: subscription({ requested }) }),
    [`DELETE ${api}/request`]: () => ((requested = null), { body: subscription() }),
  })
  const row = await screen.findByRole("row", { name: /^Studio/ })
  expect(row).toHaveTextContent("₹4,999 a month")
  expect(row).toHaveTextContent("10 GB")
  expect(within(screen.getByRole("row", { name: /^Free/ })).queryByRole("button")).not.toBeInTheDocument() // it is theirs
  await user.click(within(row).getByRole("button", { name: "Ask for Studio" }))
  await waitFor(() => expect(calls.find((c) => c.key === `POST ${api}/request`)?.body).toEqual({ plan_id: STUDIO }))
  await user.click(await screen.findByRole("button", { name: "Withdraw the request for Studio" }))
  expect(await screen.findByRole("button", { name: "Ask for Studio" })).toBeVisible()
})

test("an ended subscription, and what is owed", async () => {
  const old: Schemas["BillingRecordOut"] = { ...invoice, id: "r2", number: "UC-0", void_reason: "Wrong customer" }
  const paid: Schemas["BillingRecordOut"] = { ...invoice, id: "r3", kind: "payment", number: "UTR 77", amount: "2000.10", due_on: null }
  start(page, {
    "GET /auth/me": { body: me() },
    [`GET ${api}`]: { body: subscription({ ended: true, ended_plan: "Studio", ends_on: "2026-12-20", records: [invoice, paid, old], balance: [{ currency: "INR", due: "2998.90" }] }) },
  })
  expect(await screen.findByText("Studio ended on 20 December 2026.")).toBeVisible()
  expect(screen.getByText("To pay: ₹2,998.90")).toBeVisible()
  const table = screen.getByRole("table", { name: "Invoices and payments" })
  expect(within(table).getByRole("row", { name: /UC-1/ })).toHaveTextContent("15 December 2026")
  expect(within(table).getByRole("row", { name: /UC-0/ })).toHaveTextContent("Void: Wrong customer")
  expect(within(table).getByRole("row", { name: /UTR 77/ })).toHaveTextContent("Payment")
})

test("only owners and admins see the subscription", async () => {
  start(`/o/${ORG}/subscription`, { "GET /auth/me": { body: me("project_manager") }, [`GET ${api}`]: { status: 403, body: { detail: "Your role in this organization doesn't allow that." } } })
  expect(await screen.findByText("Your role in this organization doesn't allow that.")).toBeVisible()
  expect(screen.queryByRole("link", { name: "Subscription" })).not.toBeInTheDocument()
})

const boss = { ...me(), is_platform_admin: true }
const row: Schemas["OrganizationUsageOut"] = {
  id: ORG, name: "Patna Architects", created_at: "2026-12-01T00:00:00Z", members: 3, projects: 4, runs_this_month: 12, storage_bytes: 1_048_576, plan: "Free", ends_on: null, ended: false, requested: "Studio",
} // prettier-ignore
const platform = (plans: Schemas["ManagedPlanOut"][] = [managed(free, { is_default: true, customers: 2 }), managed(studio)]) => ({
  "GET /auth/me": { body: boss },
  "GET /admin/organizations": { body: { items: [row], total: 1 } },
  "GET /admin/plans": { body: { items: plans, total: plans.length } },
})

test("the platform's pages don't exist for anyone else", async () => {
  start("/platform", { "GET /auth/me": { body: me() } })
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible()
})

test("customers are listed with their use, their plan and what they ask for", async () => {
  const { user, calls } = start("/platform", platform())
  const found = await screen.findByRole("row", { name: /Patna Architects/ })
  expect(found).toHaveTextContent("Asks for Studio")
  expect(within(found).getByRole("link", { name: "Patna Architects" })).toHaveAttribute("href", `/platform/organizations/${ORG}`)
  await user.type(screen.getByLabelText("Find"), "patna")
  await user.click(screen.getByRole("checkbox", { name: "Only those asking for a plan" }))
  await waitFor(() => expect(calls.some((c) => c.search.get("q") === "patna" && c.search.get("requests") === "true")).toBe(true))
})

test("a plan is added with the price and limits given, and an empty limit means none", async () => {
  const { user, calls } = start("/platform", { ...platform([]), "POST /admin/plans": { status: 201, body: managed(studio) } })
  expect(await screen.findByText(/Until you add a plan, nothing is limited/)).toBeVisible()
  await user.click(screen.getByRole("button", { name: "Add a plan" }))
  const form = within(await screen.findByRole("dialog"))
  await user.type(form.getByLabelText("Name"), "Studio")
  await user.type(form.getByLabelText("Price"), "4999")
  await user.type(form.getByLabelText("People"), "5")
  await user.type(form.getByLabelText("Files (MB)"), "10240")
  await user.click(form.getByRole("checkbox", { name: /Everyone without a plan/ }))
  await user.click(form.getByRole("button", { name: "Add plan" }))
  await waitFor(() => expect(calls.find((c) => c.key === "POST /admin/plans")?.body).toEqual({
    name: "Studio", description: "", price: "4999", currency: "INR", interval: "month", max_members: 5, max_projects: null, max_runs_a_month: null, max_storage_mb: 10240, is_default: true,
  })) // prettier-ignore
})

test("a plan can be changed or no longer offered", async () => {
  const change = `PATCH /admin/plans/${STUDIO}`
  const { user, calls } = start("/platform", { ...platform(), [change]: { body: managed(studio) } })
  await user.click(await screen.findByRole("button", { name: "Change Studio" }))
  const form = within(await screen.findByRole("dialog"))
  expect(form.getByLabelText("Price")).toHaveValue("4999.00")
  await user.click(form.getByRole("checkbox", { name: "No longer offered" }))
  await user.click(form.getByRole("button", { name: "Save plan" }))
  await waitFor(() => expect(calls.find((c) => c.key === change)?.body).toMatchObject({ name: "Studio", retired: true, max_projects: null }))
})

const one = (changes: Partial<Schemas["SubscriptionOut"]> = {}): Schemas["CustomerOut"] => ({
  id: ORG, name: "Patna Architects", created_at: "2026-12-01T00:00:00Z", owners: [{ name: "Asha", email: "asha@example.com" }], subscription: subscription(changes),
}) // prettier-ignore

test("the plan of a customer is changed, starting from the one they ask for", async () => {
  const change = `PUT ${customer}/subscription`
  const { user, calls } = start(`/platform/organizations/${ORG}`, { ...platform(), [`GET ${customer}`]: { body: one({ requested: studio }) }, [change]: { body: subscription({ plan: studio }) } })
  expect(await screen.findByText("Asks for Studio, ₹4,999 a month.")).toBeVisible()
  expect(screen.getByRole("link", { name: "asha@example.com" })).toHaveAttribute("href", "mailto:asha@example.com")
  expect(screen.getByLabelText("Plan")).toHaveValue(STUDIO)
  await user.type(screen.getByLabelText("Last day"), "2027-12-31")
  await user.click(screen.getByRole("button", { name: "Change plan" }))
  await waitFor(() => expect(calls.find((c) => c.key === change)?.body).toEqual({ plan_id: STUDIO, ends_on: "2027-12-31" }))
})

test("an invoice is recorded, and a wrong one is marked void with a reason", async () => {
  const [add, cancel] = [`POST ${customer}/billing-records`, `POST ${customer}/billing-records/r1/void`]
  const { user, calls } = start(`/platform/organizations/${ORG}`, {
    ...platform(), [`GET ${customer}`]: { body: one({ records: [invoice] }) }, [add]: { status: 201, body: invoice }, [cancel]: { body: { ...invoice, void_reason: "Twice" } },
  }) // prettier-ignore
  let form = within(await screen.findByRole("form", { name: "Record an invoice or a payment" }))
  await user.type(form.getByLabelText("Number"), "UC-2")
  await user.type(form.getByLabelText("Amount"), "4999")
  await user.clear(form.getByLabelText("Date"))
  await user.type(form.getByLabelText("Date"), "2026-12-24")
  await user.click(form.getByRole("button", { name: "Record it" }))
  await waitFor(() => expect(calls.find((c) => c.key === add)?.body).toEqual({ kind: "invoice", number: "UC-2", amount: "4999", currency: "INR", issued_on: "2026-12-24", due_on: null, note: "" }))
  await waitFor(() => expect(screen.getByLabelText("Number")).toHaveValue("")) // ready for the next one
  form = within(screen.getByRole("form", { name: "Record an invoice or a payment" }))
  await user.selectOptions(form.getByLabelText("What"), "Payment")
  expect(form.queryByLabelText("Due")).not.toBeInTheDocument()
  await user.click(screen.getByRole("button", { name: "Mark UC-1 void" }))
  const dialog = within(await screen.findByRole("dialog"))
  await user.type(dialog.getByLabelText("Reason"), "Twice")
  await user.click(dialog.getByRole("button", { name: "Mark void" }))
  await waitFor(() => expect(calls.find((c) => c.key === cancel)?.body).toEqual({ reason: "Twice" }))
})
