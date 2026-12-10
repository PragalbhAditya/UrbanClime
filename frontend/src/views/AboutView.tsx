import type { AboutInfo, GridInfo } from '../backend/types'
import { ShapBars } from '../components/Charts'
import { ErrorBox, Loading } from '../components/States'

export function AboutView({ about, grid, error, retry }: { about: AboutInfo | null; grid: GridInfo; error: string | null; retry: () => void }) {
  if (error) return <ErrorBox title="Could not load the method notes" message={error} onRetry={retry} />
  if (!about) return <Loading what="Loading…" />
  return (
    <div className="mx-auto max-w-4xl space-y-6 p-4 text-sm leading-relaxed">
      <section>
        <h1 className="text-xl font-semibold">How UrbanClime works</h1>
        <p className="mt-2 max-w-3xl">{about.method}</p>
        <p className="mt-2 max-w-3xl text-(--ink-2)">Currently showing: <strong>{grid.sourceLabel}</strong> (run {grid.runId}).</p>
      </section>
      <section>
        <h2 className="font-semibold">Data</h2>
        <div className="mt-2 overflow-x-auto rounded-md border border-(--rule) bg-(--panel)">
          <table className="w-full text-sm">
            <thead className="bg-(--sunken) text-left text-xs text-(--ink-2)"><tr><th scope="col" className="p-2">Dataset</th><th scope="col" className="p-2">Used for</th><th scope="col" className="p-2">Resolution</th><th scope="col" className="p-2">Date</th></tr></thead>
            <tbody>{about.datasets.map(d => <tr key={d.name} className="border-t border-(--rule-2)"><td className="p-2">{d.name}</td><td className="p-2">{d.provides}</td><td className="p-2">{d.resolution}</td><td className="p-2">{d.date}</td></tr>)}</tbody>
          </table>
        </div>
      </section>
      <section>
        <h2 className="font-semibold">Heat risk score</h2>
        <p className="mt-1 max-w-3xl">{about.riskFormula}</p>
      </section>
      <section>
        <h2 className="font-semibold">What the ML correction relies on</h2>
        {about.shap.length ? <>
          <p className="mt-1 text-(--ink-2)">Mean absolute SHAP contribution per feature, in °C. {about.mlShipped ? 'The correction is in use.' : 'The correction is not in use: it did not beat physics-only on held-out scenes.'}</p>
          <div className="mt-2 max-w-xl"><ShapBars rows={about.shap} /></div>
        </> : <p className="mt-1 text-(--ink-2)">No ML layer in this mode.</p>}
      </section>
      <section>
        <h2 className="font-semibold">Limits</h2>
        <ul className="mt-1 list-disc space-y-1 pl-5">{about.limits.map(l => <li key={l}>{l}</li>)}</ul>
      </section>
    </div>
  )
}
