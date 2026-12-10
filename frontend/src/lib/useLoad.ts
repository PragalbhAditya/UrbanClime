import { useEffect, useState } from 'react'

export const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** Fetch on dependency change, keep the previous data while reloading (sliders don't blank the screen),
 *  ignore answers that arrive after the dependencies moved on. fn = null: nothing to load. */
export function useLoad<T>(fn: (() => Promise<T>) | null, deps: unknown[], delayMs = 0) {
  const [s, set] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: !!fn })
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!fn) return
    let live = true
    set(x => ({ ...x, loading: true, error: null }))
    const t = setTimeout(() => fn().then(
      data => { if (live) set({ data, error: null, loading: false }) },
      e => { if (live) set(x => ({ ...x, error: msg(e), loading: false })) }), delayMs)
    return () => { live = false; clearTimeout(t) }
  }, [...deps, n])   // eslint-disable-line react-hooks/exhaustive-deps
  return { ...s, reload: () => setN(k => k + 1) }
}
