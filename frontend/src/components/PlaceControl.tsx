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
    <div className="absolute right-3 top-3 z-[500] w-72 rounded-md bg-(--panel)/95 p-2.5 text-sm shadow-sm ring-1 ring-(--rule)" data-testid="place-control">
      {running ? (
        <div role="status" className="flex gap-2">
          <span className="mt-0.5 h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-(--river) border-t-transparent motion-reduce:animate-none" aria-hidden />
          <div>
            <p className="font-semibold">Modelling {job?.place?.name}…</p>
            <p className="text-xs text-(--ink-2)">{job?.step}{mins > 0 ? ` · ${mins} min` : ''}</p>
          </div>
        </div>
      ) : (
        <>
          <div className="flex gap-2">
            <button className="uc-btn uc-btn-primary flex-1" onClick={start}>Model this view</button>
            {grid.place && <button className="uc-btn" onClick={back}>Back to Patna</button>}
          </div>
          <p className="mt-1 text-xs text-(--ink-2)">
            Pan anywhere, then build real open data for the area on screen (up to 400 km², a few minutes the first time).
          </p>
        </>
      )}
      {failed && <p role="alert" className="mt-1.5 text-xs text-(--err-ink)">{failed}</p>}
    </div>
  )
}
