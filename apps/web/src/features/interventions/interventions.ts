import type { Schemas } from "@/services/api"
import { neat, VARIABLES } from "@/features/monitoring/stations"

export type Intervention = Schemas["InterventionOut"]
export type Result = Schemas["VerificationOut"]
export type DayShift = Result["measures"][number]

export const KINDS: Record<Intervention["kind"], string> = {
  tree_planting: "Trees planted",
  cool_roof: "Cool roof",
  green_roof: "Green roof",
  shade_structure: "Shade structure",
  reflective_surface: "Reflective surface",
  permeable_paving: "Permeable paving",
  garden: "Garden",
  parking_shade: "Shade over parking",
}

export const MEASURES: Record<DayShift["measure"], string> = { mean: "Average", hottest: "Hottest hour", coolest: "Coolest hour" }
const OF_DAY: Record<DayShift["measure"], string> = { mean: "daily average", hottest: "hottest hour of the day", coolest: "coolest hour of the day" }

/** Below this many days on either side the server gives no verdict. */
const FEWEST_DAYS = 14

const lower = (value: number) => (value < 0 ? "lower" : "higher")
export const signed = (value: number) => `${Number(neat(value)) < 0 ? "−" : ""}${neat(Math.abs(value))}`

export function amountOf(change: number, unit: string): string {
  if (Number(neat(change)) === 0) return "no different"
  const [down, up] = unit === "°C" ? ["cooler", "warmer"] : ["lower", "higher"]
  return `${neat(Math.abs(change))} ${unit} ${change < 0 ? down : up}`
}

export const measureName = ({ variable }: Pick<Result, "variable">, measure: DayShift["measure"]) =>
  `${OF_DAY[measure]} of ${VARIABLES[variable].title.toLowerCase()}`

/** What the days show, in words. Only a clear result is called a measured change. */
export function say(result: Result): { title: string; text: string } {
  const { verdict, unit, before, after, placebo } = result
  const main = result.measures[0]!
  const { change, low, high, drift } = main
  const amount = (value: number) => `${neat(Math.abs(value))} ${unit}`
  const name = measureName(result, main.measure)
  if (verdict === "too_few_days" || change === null) {
    return {
      title: "Not enough days yet",
      text: `Each period needs ${FEWEST_DAYS} days on which every station measured for at least 22 hours. There are ${before.days} before the works and ${after.days} after.`,
    }
  }
  if (verdict === "no_control") {
    return {
      title: "No control to compare with",
      text: `The ${name} is ${amount(change)} ${lower(change)} after the works. Without a station where nothing changed, the intervention and the weather can't be told apart.`,
    }
  }
  if (verdict === "already_moving") {
    return {
      title: "The places were already drifting apart",
      text: `Before the works began, the difference between the stations had already moved by ${amount(placebo?.change ?? 0)}. A change after them can't be put down to the intervention.`,
    }
  }
  const moved = Number(neat(change)) === 0 ? "the same" : `${amount(change)} ${lower(change)}`
  const against = `Set against the control, the ${name} is ${moved} after the works.`
  if (low === null || high === null) {
    return { title: "No clear change", text: `${against} The readings never vary from day to day, so there is no telling how sure this is. Check the stations.` }
  }
  if (verdict === "small") {
    return {
      title: "Too small to tell",
      text: `${against} Two places where nothing is built can drift apart by ${neat(drift ?? 0)} ${unit} on their own, so this isn't evidence of an effect.`,
    }
  }
  if (verdict === "unclear") {
    return {
      title: "No clear change",
      text: `${against} The 95% interval runs from ${amount(low)} ${lower(low)} to ${amount(high)} ${lower(high)}, which includes no change at all.`,
    }
  }
  const [near, far] = [low, high].map(Math.abs).sort((a, b) => a - b) as [number, number]
  return {
    title: `Measured: ${amountOf(change, unit)}`,
    text: `${against} The 95% interval runs from ${neat(near)} to ${neat(far)} ${unit} ${lower(change)}.`,
  }
}

const day = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...options })
const [ALONE, WITH_MONTH, WHOLE] = [day({ day: "numeric" }), day({ day: "numeric", month: "long" }), day({ day: "numeric", month: "long", year: "numeric" })]
/** "1 to 3 April 2026": calendar days, the same wherever they are read. */
export function days(first: string, last: string): string {
  const [from, to] = [new Date(first), new Date(last)]
  if (first === last) return WHOLE.format(to)
  const short = first.slice(0, 7) === last.slice(0, 7) ? ALONE : first.slice(0, 4) === last.slice(0, 4) ? WITH_MONTH : WHOLE
  return `${short.format(from)} to ${WHOLE.format(to)}`
}
