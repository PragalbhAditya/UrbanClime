import type { Schemas } from "@/services/api"

export type Compared = Schemas["DesignsComparedOut"]
export type Measure = Schemas["MeasureOut"]
export type Study = Schemas["ComparedStudyOut"]

export const MOST_DESIGNS = 6 // the API takes no more at once
const SAME = 0.01 // app/comparison.py has the same: a smaller difference makes no design better

const same = (a: number, b: number) => Math.abs(a - b) <= SAME * Math.max(Math.abs(a), Math.abs(b))
const written = (value: number) =>
  new Intl.NumberFormat("en", { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2 }).format(value)

export const amount = (value: number, unit: string) => `${written(value)} ${unit}`.trim()

/** Which designs do best, or none when they are all the same. */
export function best({ better, values }: Pick<Measure, "better" | "values">): number[] {
  const known = values.filter((v) => v !== null)
  if (!better || known.length < 2) return []
  const top = better === "less" ? Math.min(...known) : Math.max(...known)
  if (known.every((v) => same(v, top))) return []
  return values.flatMap((v, i) => (v !== null && same(v, top) ? [i] : []))
}

/** How far a value is from the first design's, in words. */
export function change(value: number | null, first: number | null | undefined, unit: string): string | null {
  if (value === null || first === null || first === undefined) return null
  if (same(value, first)) return "the same"
  const word = value > first ? "more" : "less"
  const gap = Math.abs(value - first)
  if (unit === "%") return `${written(gap)} points ${word}`
  if (unit === "°C" || first === 0) return `${amount(gap, unit)} ${word}`
  return `${Math.round((gap / Math.abs(first)) * 100)} % ${word}`
}

const LINE = 15 // px from one line of small text to the next

/** Heights for labels, each moved down until it is clear of those above it. */
export function apart(labels: { left: number; right: number; y: number }[]): number[] {
  const heights = labels.map((l) => l.y)
  const order = labels.map((_, i) => i).sort((a, b) => labels[a]!.y - labels[b]!.y)
  order.forEach((i, n) => {
    for (const j of order.slice(0, n)) {
      const beside = labels[i]!.right < labels[j]!.left || labels[j]!.right < labels[i]!.left
      if (!beside && heights[i]! < heights[j]! + LINE) heights[i] = heights[j]! + LINE
    }
  })
  return heights
}

export const list = (words: string[]) => new Intl.ListFormat("en-GB").format(words)

const UNKNOWN = "run before conditions were recorded"

/** What is known of one study, for which designs it is missing, and which run to repeat for them. */
export function standing(study: Study, names: Record<string, string>): { text: string; missing: string[]; like: string | null } {
  const { runs, again } = study
  const like = study.like ?? runs.find((r) => r.job_id && r.state !== "running")?.job_id ?? null
  const missing = runs.filter((r) => r.state !== "running" && (again || r.state !== "used")).map((r) => r.design_id)
  if (runs.every((r) => r.state === "none")) return { text: "Nobody has run this study yet.", missing: [], like: null }
  const told = runs.flatMap(({ design_id, state, revision, differs }) => {
    const name = names[design_id] ?? "A design"
    if (state === "none") return [`${name} has no result yet.`]
    if (state === "running") return [`${name} is running now.`]
    if (state === "older_version") return [`${name} changed after its last result, which was for version ${revision}.`]
    if (state !== "other_conditions") return []
    return [differs.includes(UNKNOWN) ? `${name} was ${UNKNOWN}.` : `${name} was run with another ${list(differs)}.`]
  })
  if (again) told.unshift("The plot or its surroundings changed after these runs.")
  return { text: told.join(" ") || "Run under the same conditions for every design.", missing: like ? missing : [], like }
}
