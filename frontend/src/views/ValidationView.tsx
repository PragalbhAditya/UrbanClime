import { useState } from 'react'
import type { LoggerResult, Metrics, SourceBlock, ValidationReport } from '../backend/types'
import { BiasByHour, Scatter } from '../components/Charts'
import { Empty, ErrorBox, Loading } from '../components/States'
import { CsvError, MAX_BYTES, parseLoggerCsv } from '../lib/csv'
import { fmt } from '../lib/format'

function MetricRow({ m }: { m: Metrics }) {
  const cells: [string, string][] = [['RMSE', `${fmt(m.rmse, 2)} °C`], ['MAE', `${fmt(m.mae, 2)} °C`], ['R²', fmt(m.r2, 2)], ['Bias', `${fmt(m.bias, 2)} °C`], ['Pairs', String(m.n)]]
  return (
    <dl className="mt-2 grid grid-cols-5 gap-2 text-center">
      {cells.map(([k, v]) => <div key={k} className="rounded bg-(--sunken) p-2"><dt className="text-xs text-(--ink-2)">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd></div>)}
    </dl>
  )
}

function SourceCard({ title, b }: { title: string; b: SourceBlock }) {
  return (
    <section className="rounded-md border border-(--rule) bg-(--panel) p-4" aria-labelledby={`h-${title}`}>
      <h2 id={`h-${title}`} className="font-semibold">{title}</h2>
      {!b.available || !b.metrics ? <Empty>{b.note || 'No ground truth available for this source yet.'}</Empty> : <>
        <MetricRow m={b.metrics} />
        {b.extra?.map(x => <p key={x} className="mt-2 text-sm text-(--ink-2)">{x}</p>)}
        <p className="mt-2 text-sm text-(--ink-2)">{b.note}</p>
        <div className="mt-3 flex flex-wrap gap-6">
          {b.scatter && b.scatter.length > 0 && <Scatter points={b.scatter} label={`${title}, observed vs model`} />}
          {b.byHour && b.byHour.length > 0 && <BiasByHour rows={b.byHour} />}
        </div>
      </>}
    </section>
  )
}

export function ValidationView({ report, loading, error, onUpload, retry }: {
  report: ValidationReport | null; loading: boolean; error: string | null; retry: () => void
  onUpload: (file: File, text: string) => Promise<LoggerResult>
}) {
  const [upload, setUpload] = useState<{ busy: boolean; error: string | null; result: LoggerResult | null; preRejected: { line: number; error: string }[] }>({ busy: false, error: null, result: null, preRejected: [] })

  async function onFile(file: File | undefined) {
    if (!file) return
    if (file.size > MAX_BYTES) { setUpload({ busy: false, error: `${file.name} is ${(file.size / 2 ** 20).toFixed(1)} MB. The limit is 5 MB.`, result: null, preRejected: [] }); return }
    const text = await file.text()
    try {
      const parsed = parseLoggerCsv(text)
      setUpload({ busy: true, error: null, result: null, preRejected: parsed.rejected })
      const result = await onUpload(file, text)
      setUpload({ busy: false, error: null, result, preRejected: parsed.rejected })
    } catch (e) {
      const msg = e instanceof CsvError ? e.message : (e as Error).message
      setUpload({ busy: false, error: msg, result: null, preRejected: [] })
    }
  }

  const res = upload.result
  const loggerBlock: SourceBlock | null = res && res.items.length ? {
    available: true, note: res.note, metrics: res.overall,
    scatter: res.items.flatMap(it => it.byHour.map(h => [h.obs, h.model] as [number, number])),
    byHour: aggregateBias(res), extra: res.items.map(it => `${it.loggerId}: ${it.n} readings, ${it.mode}, RMSE ${fmt(it.metrics.rmse, 2)} °C.`),
  } : null

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <h1 className="text-xl font-semibold tracking-tight">Validation Lab</h1>
      <p className="max-w-3xl text-sm text-(--ink-2)">How well does the model match measurements? Every number here is computed from data, never typed in. Surface temperature is checked against Landsat scenes held out from calibration; air temperature against Patna airport and street-level loggers. Night hours have no satellite check.</p>
      {report?.notice && <div role="note" className="rounded-md border border-(--warn-rule) bg-(--warn-bg) p-3 text-sm text-(--warn-ink)" data-testid="validation-notice">{report.notice}</div>}
      {error ? <ErrorBox title="Could not load validation results" message={error} onRetry={retry} /> : loading || !report ? <Loading what="Loading validation results…" /> : <>
        <SourceCard title="Landsat surface temperature (held-out scenes)" b={report.landsat} />
        {report.landsat.available && <p className="text-sm text-(--ink-2)">ML correction: {report.ml.shipped ? 'in use' : 'not in use'} ({report.ml.reason}).</p>}
        <SourceCard title="Patna airport air temperature" b={report.airport} />
        <SourceCard title="Street-level loggers" b={loggerBlock ?? report.loggers} />
      </>}
      <section className="rounded-md border border-(--rule) bg-(--panel) p-4" aria-labelledby="upload-h">
        <h2 id="upload-h" className="font-semibold">Upload logger data</h2>
        <p className="mt-1 text-sm text-(--ink-2)">CSV with the header <code className="rounded bg-(--sunken) px-1">logger_id,lat,lon,timestamp,temp_c</code>. Add lines such as <code className="rounded bg-(--sunken) px-1"># height_m=2</code> at the top to record height and shielding. Times without a timezone are read as IST. Up to 5 MB.</p>
        <label className="uc-btn mt-3 inline-block cursor-pointer">
          Choose CSV file
          <input type="file" accept=".csv,text/csv" className="sr-only" onChange={e => onFile(e.target.files?.[0])} data-testid="logger-file" />
        </label>
        {upload.busy && <Loading what="Comparing loggers with the model…" />}
        {upload.error && <ErrorBox title="File not accepted" message={upload.error} />}
        {(res || upload.preRejected.length > 0) && (
          <div className="mt-3 text-sm" data-testid="upload-report">
            {res && <p>{res.accepted} readings accepted.</p>}
            {(res?.rejected ?? upload.preRejected).length > 0 && <>
              <p className="mt-1 font-semibold">{(res?.rejected ?? upload.preRejected).length} line(s) skipped:</p>
              <ul className="mt-1 max-h-40 list-disc overflow-auto pl-5 text-(--err-ink)">{(res?.rejected ?? upload.preRejected).map(r => <li key={r.line}>Line {r.line}: {r.error}</li>)}</ul>
            </>}
          </div>
        )}
      </section>
    </div>
  )
}

function aggregateBias(res: LoggerResult) {
  const by = new Map<number, number[]>()
  for (const it of res.items) for (const h of it.byHour) by.set(h.hour, [...(by.get(h.hour) ?? []), h.bias])
  return [...by].sort((a, b) => a[0] - b[0]).map(([hour, v]) => ({ hour, bias: v.reduce((s, x) => s + x, 0) / v.length }))
}
