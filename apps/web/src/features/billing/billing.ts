import { bytes } from "@/lib/format"
import type { Schemas } from "@/services/api"

export type Plan = Schemas["PlanOut"]
type Limited = "max_members" | "max_projects" | "max_runs_a_month" | "max_storage_mb"

/** What a plan can limit: its name, what is used of it, and how to write it. */
export const LIMITS: { key: Limited; label: string; used: (u: Schemas["UsageOut"]) => number; write: (n: number) => string }[] = [
  { key: "max_members", label: "People", used: (u) => u.members, write: String },
  { key: "max_projects", label: "Active projects", used: (u) => u.projects, write: String },
  { key: "max_runs_a_month", label: "Simulations this month", used: (u) => u.runs_this_month, write: String },
  { key: "max_storage_mb", label: "Files", used: (u) => u.storage_bytes / 1024 ** 2, write: (mb) => bytes(mb * 1024 ** 2) },
]

/** Amounts come as text, so that no cent is lost on the way. */
export function money(amount: string, currency: string): string {
  const whole = /^-?\d+(\.0+)?$/.test(amount)
  return new Intl.NumberFormat("en-IN", { style: "currency", currency, minimumFractionDigits: whole ? 0 : 2 }).format(Number(amount))
}

export const cost = ({ price, currency, interval }: Pick<Plan, "price" | "currency" | "interval">) => (Number(price) === 0 ? "Free of charge" : `${money(price, currency)} a ${interval}`)
export const limit = (most: number | null, write: (n: number) => string = String) => (most === null ? "No limit" : write(most))

const long = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" })
export const day = (iso: string) => long.format(new Date(iso)) // a date without a time is the same day everywhere
