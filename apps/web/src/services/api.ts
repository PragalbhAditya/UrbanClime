import createClient from "openapi-fetch"
import type { components, paths } from "@/types/api"

export type Schemas = components["schemas"]

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export const http = createClient<paths>({
  baseUrl: window.location.origin,
  fetch: (request) => globalThis.fetch(request),
})

function explain(status: number, error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail
  if (typeof detail === "string") return detail
  if (Array.isArray(detail) && detail[0]) {
    const { loc, msg } = detail[0] as { loc: (string | number)[]; msg: string }
    const why = msg.replace(/^Value error, /, "")
    return loc.at(-1) === "body" ? why : `${String(loc.at(-1)).replaceAll("_", " ")}: ${why}`
  }
  if (status === 413) return "This file is too large. Files can be up to 50 MB."
  return "Something went wrong on our side. Try again."
}

/** Returns the data, or throws an ApiError whose message can be shown as it is. */
export async function call<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result
  try {
    result = await request
  } catch {
    throw new ApiError(0, "Can't reach UrbanClime. Check your connection and try again.")
  }
  if (!result.response.ok) throw new ApiError(result.response.status, explain(result.response.status, result.error))
  return result.data as T
}
