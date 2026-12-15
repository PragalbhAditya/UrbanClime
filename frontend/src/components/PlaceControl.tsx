import { useEffect, useState } from 'react'
import type { Backend, Bbox, GridInfo, PlaceJob } from '../backend/types'

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** "Model this view": the server downloads open data for the area on screen, runs the model, then the page reloads
 *  on the new area. API backend only (the in-browser demo has no data pipeline). */
export function PlaceControl({ backend, grid, view }: { backend: Backend; grid: GridInfo; view: () => Bbox | null }) {
  const [job, setJob] = useState<PlaceJob | null>(null)
  const [error, setError] = useState<string | null>(null)
  const running = job?.status === 'running'

  useEffect(() => { backend.placeStatus?.().then(setJob).catch(() => {}) }, [backend])   // resume a build after a reload
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => backend.placeStatus!()
      .then(j => { setJob(j); if (j.status === 'done') window.location.reload() })
      .catch(e => setError(msg(e))), 3000)
    return () => clearInterval(t)
  }, [running, backend])

  if (!backend.buildPlace) return null
  const start = () => {
    const b = view()
    if (!b) return
    setError(null)
    backend.buildPlace!(b).then(setJob).catch(e => setError(msg(e)))
  }
  const back = () => backend.clearPlace!().then(() => window.location.reload()).catch(e => setError(msg(e)))
  const mins = job?.started ? Math.floor((Date.now() - Date.parse(job.started)) / 60000) : 0
  const failed = error ?? (job?.status === 'error' ? job.message ?? 'The build failed.' : null)

  return (
    <div className="absolute right-3 top-3 z-[500] flex max-w-72 flex-col items-end gap-1.5 text-sm" data-testid="place-control">
      {running ? (
        <div role="status" className="flex gap-2 rounded-md bg-(--panel)/95 p-2.5 shadow-sm ring-1 ring-(--rule)">
          <span className="mt-0.5 h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-(--river) border-t-transparent motion-reduce:animate-none" aria-hidden />
          <div>
            <p className="font-semibold">Modelling {job?.place?.name}…</p>
            <p className="text-xs text-(--ink-2)">{job?.step}{mins > 0 ? `, ${mins} min` : ''}</p>
          </div>
        </div>
      ) : (
        <div className="flex gap-1.5">
          {grid.place && <button className="uc-btn shadow-sm" onClick={back}>Back to Patna</button>}
          <button className="uc-btn shadow-sm" onClick={start}
            title="Pan to any area, then build its heat map from open data (up to 400 km², a few minutes the first time).">Model this view</button>
        </div>
      )}
      {failed && <p role="alert" className="rounded-md bg-(--err-bg) px-2 py-1 text-xs text-(--err-ink) shadow-sm">{failed}</p>}
    </div>
  )
}
