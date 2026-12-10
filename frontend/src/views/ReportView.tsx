import type { V2 } from '../backend/v2'
import { ErrorBox, Loading } from '../components/States'
import { NeedsServer, Page, Provenance, Table } from '../components/Ui'
import { download } from '../lib/exportCsv'
import { useState } from 'react'
import { useLoad } from '../lib/useLoad'

/** The Heat Action Intelligence report. PDF = the browser's own print-to-PDF of this page (print CSS hides the app chrome). */
export function ReportView({ v2, date }: { v2: V2 | null; date: string }) {
  const [zone, setZone] = useState('')
  const r = useLoad(v2 ? () => v2.actionPlan(date, zone || undefined) : null, [v2, date, zone])
  const a = r.data
  return (
    <Page title="Reports" lede="A heat action report for the selected day, assembled from the computed results. Save it as PDF with your browser's print dialog, or download the data behind it.">
      {!v2 ? <NeedsServer what="The heat action report" /> : <>
        <div className="uc-noprint flex flex-wrap items-end gap-2">
          <label className="text-sm">Report for
            <select value={zone} onChange={e => setZone(e.target.value)} data-testid="report-area"
              className="ml-2 rounded border border-(--rule) bg-(--panel) px-2 py-1">
              <option value="">The whole area</option>
              {(a?.zones ?? []).map(z => <option key={z.zone_id} value={z.zone_id}>{z.name} ({z.category} HVI)</option>)}
            </select>
          </label>
          <button className="uc-btn uc-btn-primary" onClick={() => window.print()} disabled={!a} data-testid="print">Print or save as PDF</button>
          <button className="uc-btn" disabled={!a} onClick={() => a && download(new Blob([JSON.stringify(a, null, 2)], { type: 'application/json' }), `urbanclime_heat_action_${a.date}${a.zone_id ? `_${a.zone_id}` : ''}_${a.data_source}.json`)}>Download as JSON</button>
        </div>
        {r.error && <ErrorBox title="The report did not load" message={r.error} onRetry={r.reload} />}
        {r.loading && !a && <Loading what="Assembling the report…" />}
        {a && (
          <article className="uc-print-page space-y-5 rounded-md border border-(--rule) bg-(--panel) p-6" data-testid="report">
            <header className="border-b border-(--rule) pb-3">
              <h2 className="text-2xl font-semibold tracking-tight">{a.title}</h2>
              <p className="mt-1 text-sm text-(--ink-2)">Modelled day {a.date}. Generated {a.generated_utc.replace('T', ' ').replace(/\+00:00$/, '')} UTC from run {a.run_id}.</p>
              {a.data_source === 'synthetic' && <p className="mt-2 rounded bg-(--warn-bg) p-2 text-sm font-semibold text-(--warn-ink)">Synthetic demonstration data. Nothing in this report describes the real city.</p>}
            </header>
            {a.sections.map(s => (
              <section key={s.id} aria-labelledby={`rep-${s.id}`} className="break-inside-avoid-page">
                <h3 id={`rep-${s.id}`} className="font-semibold">{s.title}</h3>
                <p className="mt-1 max-w-[75ch] whitespace-pre-line text-sm leading-relaxed">{s.text}</p>
                {s.table && s.table.rows.length > 0 && <div className="mt-2"><Table columns={s.table.columns} rows={s.table.rows.map(row => row.map(c => c ?? '–'))} /></div>}
              </section>
            ))}
            <footer className="border-t border-(--rule) pt-3"><Provenance p={a.provenance} /></footer>
          </article>
        )}
      </>}
    </Page>
  )
}
