import { useState } from 'react'
import type { Backend, GridInfo } from '../backend/types'
import type { V2 } from '../backend/v2'
import { ShapBars } from '../components/Charts'
import { ErrorBox, Loading } from '../components/States'
import { Page, Provenance, Section, Table } from '../components/Ui'
import { useLoad } from '../lib/useLoad'

const kb = (b: number) => (b >= 2 ** 20 ? `${(b / 2 ** 20).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} kB`)
const INTEGRITY: Record<string, string> = { ok: 'matches', mismatch: 'CHANGED since written', unrecorded: 'no hash recorded' }

export function DataView({ v2, backend, grid }: { v2: V2; backend: Backend; grid: GridInfo }) {
  const [verify, setVerify] = useState(false)
  const ds = useLoad(() => v2.datasets(verify), [v2, verify])
  const lg = useLoad(() => v2.loggers(), [v2])
  const ab = useLoad(() => backend.about(), [backend])
  const d = ds.data, about = ab.data
  return (
    <Page wide title="Data Explorer" lede="How the model works, every input it reads and where it came from. Download any layer as a GeoTIFF.">
      {ab.error && <ErrorBox title="The method notes did not load" message={ab.error} onRetry={ab.reload} />}
      {about && (
        <Section title="How UrbanClime works">
          <p className="max-w-3xl leading-relaxed">{about.method}</p>
          <p className="mt-2 max-w-3xl text-(--ink-2)">Showing {grid.sourceLabel}, run <span className="font-mono">{grid.runId}</span>.</p>
          <h3 className="mt-4 font-semibold">Heat risk score</h3>
          <p className="mt-1 max-w-3xl">{about.riskFormula}</p>
          {about.shap.length > 0 && <>
            <h3 className="mt-4 font-semibold">What the ML correction relies on</h3>
            <p className="mt-1 text-(--ink-2)">Mean absolute SHAP contribution per feature, in °C. {about.mlShipped ? 'The correction is in use.' : 'The correction is not in use: it did not beat physics-only on held-out scenes.'}</p>
            <div className="mt-2 max-w-xl"><ShapBars rows={about.shap} /></div>
          </>}
          <h3 className="mt-4 font-semibold">Limits</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5">{about.limits.map(l => <li key={l}>{l}</li>)}</ul>
        </Section>
      )}
      {ds.error && <ErrorBox title="The catalogue did not load" message={ds.error} onRetry={ds.reload} />}
      {ds.loading && !d && <Loading what={verify ? 'Re-hashing every cached file…' : 'Loading the catalogue…'} />}
      {d && <>
        <Section title="Sources">
          <Table columns={['Dataset', 'Used for', 'Resolution', 'Date or version']}
            rows={d.catalogue.map(c => [c.name, c.provides, c.resolution, [c.date, c.version].filter(Boolean).join(', ')])} />
        </Section>
        <Section title={`Cached layers (${d.files.length})`}>
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <button className="uc-btn" onClick={() => (verify ? ds.reload() : setVerify(true))} disabled={ds.loading} data-testid="verify">
              {ds.loading && verify ? 'Checking…' : 'Check file integrity'}
            </button>
            <span className="text-xs text-(--ink-2)">{d.integrity_note}</span>
          </div>
          <Table testId="files" columns={['Layer', 'Source', 'Written or acquired', 'Size', 'Integrity', '']} numeric={[3]}
            rows={d.files.map(f => [f.layer, f.source ?? '–', f.created?.slice(0, 10) ?? '–', kb(f.bytes),
              f.integrity == null ? 'not checked' : <span className={f.integrity === 'mismatch' ? 'font-semibold text-(--err-ink)' : ''}>{INTEGRITY[f.integrity] ?? f.integrity}</span>,
              <a className="text-(--river) underline" href={v2.downloadUrl(f.layer)} download>GeoTIFF</a>])} />
        </Section>
        <Section title="Model runs">
          <p className="mb-2 text-(--ink-2)">One run per modelled day: 24 hourly maps of surface temperature (served), air temperature, and the physics-only surface temperature before the ML correction.</p>
          <Table columns={['Day', 'Run', 'Layers']}
            rows={d.runs.map(r => [r.date, <span className="font-mono">{r.run_id}</span>,
              <span className="flex flex-wrap gap-2">{r.layers.map(l => <a key={l} className="text-(--river) underline" href={v2.downloadUrl(l)} download>{l.split('/').pop()}</a>)}</span>])} />
        </Section>
        <Section title="Uploaded logger files">
          {!lg.data?.items.length ? <p className="text-(--ink-2)">None yet. Upload street-level logger CSVs in the Validation Lab.</p>
            : <Table columns={['File', 'Rows', 'Size', 'Notes']} numeric={[1, 2]} rows={lg.data.items.map(i => [i.file, i.rows, kb(i.bytes), Object.entries(i.metadata).map(([k, v]) => `${k}: ${v}`).join(', ')])} />}
        </Section>
        <Provenance p={d.provenance} />
      </>}
    </Page>
  )
}
