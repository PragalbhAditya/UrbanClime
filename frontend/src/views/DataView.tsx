import { useState } from 'react'
import type { AboutInfo, GridInfo } from '../backend/types'
import type { V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { NeedsServer, Page, Provenance, Section, Table } from '../components/Ui'
import { useLoad } from '../lib/useLoad'
import { AboutView } from './AboutView'

const kb = (b: number) => (b >= 2 ** 20 ? `${(b / 2 ** 20).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} kB`)
const INTEGRITY: Record<string, string> = { ok: 'matches', mismatch: 'CHANGED since written', unrecorded: 'no hash recorded' }

export function DataView({ v2, grid, about, aboutError, retryAbout }: { v2: V2 | null; grid: GridInfo; about: AboutInfo | null; aboutError: string | null; retryAbout: () => void }) {
  const [verify, setVerify] = useState(false)
  const ds = useLoad(v2 ? () => v2.datasets(verify) : null, [v2, verify])
  const lg = useLoad(v2 ? () => v2.loggers() : null, [v2])
  const d = ds.data
  return (
    <Page wide title="Data Explorer" lede="Every input the model reads, where it came from, and the computed layers. Download any layer as a GeoTIFF and check that cached files have not changed since they were written.">
      {!v2 ? <NeedsServer what="The data catalogue and layer downloads" /> : <>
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
                {ds.loading && verify ? 'Checking…' : 'Check file integrity (SHA-256)'}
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
      </>}
      <AboutView about={about} grid={grid} error={aboutError} retry={retryAbout} />
    </Page>
  )
}
