import { ApiBackend } from './api'
import { BrowserBackend } from './browser'
import type { Backend } from './types'

/** VITE_API_URL set -> FastAPI backend ("/" = same origin); unset -> fully in-browser synthetic demo. */
export function createBackend(): Backend {
  const url = import.meta.env.VITE_API_URL as string | undefined
  return url ? new ApiBackend(url) : new BrowserBackend()
}
