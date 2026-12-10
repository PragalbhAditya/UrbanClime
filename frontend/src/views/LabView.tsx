import type { GridInfo } from '../backend/types'
import type { V2 } from '../backend/v2'
import { CLASS_LABELS, CLASSES } from '../backend/types'
import { ErrorBox, Loading } from '../components/States'
import { MiniMap, Provenance, Section, Table } from '../components/Ui'
import { deltaScale } from '../lib/colors'
import { fmt } from '../lib/format'
import { download } from '../lib/exportCsv'
import { useLoad } from '../lib/useLoad'

const label = (k: string) => CLASS_LABELS[k as (typeof CLASSES)[number]] ?? k

function Histogram({ edges, counts }: { edges: number[]; counts: number[] }) {
  const max = Math.max(...counts, 1), W = 300, H = 110, bw = (W - 10) / counts.length
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="uc-chart w-full max-w-[320px]" role="img" aria-label="Distribution of served-map errors on held-out scenes">
        {counts.map((c, i) => <rect key={i} x={5 + i * bw} y={H - 18 - (c / max) * (H - 26)} width={bw - 1} height={(c / max) * (H - 26)}
          style={{ fill: edges[i] < 0 ? '#4393C3' : '#D6604D' }} />)}
        {[0, Math.floor(counts.length / 2), counts.length].map(i => <text key={i} x={5 + i * bw} y={H - 4} fontSize="10" textAnchor="middle">{edges[i]}</text>)}
      </svg>
      <figcaption className="text-xs text-(--ink-2)">Model − observed, °C, every held-out pixel. Blue: model too cool.</figcaption>
    </figure>
  )
}

export function LabExtras({ v2, grid, date }: { v2: V2; grid: GridInfo; date: string }) {
  const em = useLoad(() => v2.errormap(), [v2])
  const un = useLoad(() => v2.uncertainty(date), [v2, date])
  const e = em.data
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 pb-6">
      <h2 className="pt-2 text-lg font-semibold">The served maps against held-out scenes</h2>
      {em.error && <ErrorBox title="Error map did not load" message={em.error} onRetry={em.reload} />}
      {em.loading && !e && <Loading what="Comparing served maps with held-out Landsat scenes…" />}
      {e && !e.available && <Section title="Not available here">{e.note}</Section>}
      {e?.available && <>
        <div className="uc-noprint flex flex-wrap gap-2">
        <button className="uc-btn" onClick={() => window.print()} data-testid="print-validation">Print or save as PDF</button>
        <button className="uc-btn" data-testid="download-validation" onClick={() => {
          const { maps: _maps, ...metrics } = e     // the metrics and their provenance; the error maps are GeoTIFF-sized
          download(new Blob([JSON.stringify(metrics, null, 2)], { type: 'application/json' }), `urbanclime_validation_${e.data_source}_${e.run_id}.json`)
        }}>Download these results (JSON)</button>
        </div>
        {e.notice && <p role="note" className="rounded-md border border-(--warn-rule) bg-(--warn-bg) p-3 text-sm text-(--warn-ink)">{e.notice}</p>}
        {e.split && <Section title="No leakage: how scenes were split">
          <p>{e.split.train.length} calibration scenes, {e.split.holdout.length} held-out scenes ({e.split.holdout.join(', ')}). Rule: {e.split.rule}.</p>
        </Section>}
        {e.ablation && <Section title="What each model stage adds (held-out scenes)">
          <p className="mb-2 text-(--ink-2)">Pattern RMSE removes each day's overall offset (mostly from the weather inputs) and measures where heat is placed within the city, which is what ranking and planning use.</p>
          <Table testId="ablation" columns={['Stage', 'RMSE', 'Pattern RMSE', 'Bias', 'R²', 'Pixels']} numeric={[1, 2, 3, 4, 5]}
            rows={e.ablation.map(a => [a.stage, `${fmt(a.rmse, 2)} °C`, `${fmt(a.pattern_rmse, 2)} °C`, `${fmt(a.bias, 2)} °C`, fmt(a.r2, 2), a.n.toLocaleString()])} />
        </Section>}
        {e.baselines && <Section title="Against simple baselines (pattern RMSE, lower is better)">
          <ul className="space-y-1">
            {([['UrbanClime served maps', e.baselines.model], ['Land-cover regression fitted on the calibration scenes', e.baselines.landcover_regression], ['Uniform: same temperature everywhere', e.baselines.uniform]] as const).map(([k, v]) => (
              <li key={k} className="grid grid-cols-[16rem_1fr_4rem] items-center gap-2">
                <span>{k}</span><span className="h-2.5 rounded-sm bg-(--river)" style={{ width: `${(v / Math.max(e.baselines!.uniform, 0.01)) * 100}%` }} aria-hidden />
                <span className="text-right tabular-nums">{fmt(v, 2)} °C</span>
              </li>))}
          </ul>
        </Section>}
        <div className="grid gap-4 md:grid-cols-2">
          {e.maps && <Section title="Where the served map is too warm or too cool">
            <MiniMap grid={grid} values={e.maps.mean_residual} scale={{ ...deltaScale([e.maps.mean_residual]), note: 'Blue: model too cool. Red: model too warm. Blank: no clear held-out pixel.' }} title="Mean error over held-out scenes (model − Landsat), °C" />
          </Section>}
          <Section title="Error by land cover and by day">
            {e.by_class && <Table columns={['Cover', 'RMSE', 'Bias', 'Pixels']} numeric={[1, 2, 3]}
              rows={Object.entries(e.by_class).map(([k, m]) => [label(k), `${fmt(m.rmse, 2)} °C`, `${fmt(m.bias, 2)} °C`, m.n.toLocaleString()])} />}
            {e.days && <div className="mt-2"><Table columns={['Held-out day', 'RMSE', 'Pattern', 'Offset']} numeric={[1, 2, 3]}
              rows={e.days.map(d => [d.date, `${fmt(d.rmse, 2)} °C`, `${fmt(d.pattern_rmse, 2)} °C`, `${(Math.round(d.offset * 10) / 10 || 0).toFixed(1)} °C`])} /></div>}
            {e.histogram && <div className="mt-3"><Histogram {...e.histogram} /></div>}
          </Section>
        </div>
        <Provenance p={e.provenance} />
      </>}

      <h2 className="pt-2 text-lg font-semibold">Uncertainty and data quality, kept apart</h2>
      {un.error && <ErrorBox title="Uncertainty did not load" message={un.error} onRetry={un.reload} />}
      {un.data && <>
        <p className="text-sm text-(--ink-2)">{un.data.distinction}</p>
        <div className="grid gap-4 md:grid-cols-2">
          <Section title="Model uncertainty: expected daytime surface error">
            <MiniMap grid={grid} values={un.data.maps.ts_day_rmse} scale={{ kind: 'seq', min: 0, max: Math.max(1, Math.ceil(Math.max(...Object.values(un.data.ts_day.by_class_rmse)))) }} title="Held-out RMSE for each cell's dominant cover, °C" />
            <p className="mt-2 text-xs text-(--ink-2)">{un.data.ts_day.note}</p>
            <p className="mt-1 text-xs text-(--ink-2)">Night: {un.data.ts_night.note} Air temperature: {un.data.ta.rmse != null ? `${fmt(un.data.ta.rmse, 2)} °C RMSE at the airport. ` : ''}{un.data.ta.note}</p>
            <p className="mt-1 text-xs text-(--ink-2)">ML inputs outside their training range in {Math.round(un.data.extrapolation.share * 100)} % of cells. {un.data.extrapolation.note}</p>
          </Section>
          <Section title={`Data quality: mean score ${fmt(un.data.data_quality.mean_score, 0)} of 100`}>
            <MiniMap grid={grid} values={un.data.maps.data_quality} scale={{ kind: 'seq', min: 0, max: 100, unit: '/100' }} title="Input data quality score" />
            <ul className="mt-2 list-disc space-y-0.5 pl-4 text-xs text-(--ink-2)">
              {Object.entries(un.data.data_quality.definitions).map(([k, v]) => <li key={k}><span className="font-medium text-(--ink)">{k}:</span> {v}</li>)}
              <li>Not scored: {un.data.data_quality.not_scored}.</li>
            </ul>
          </Section>
        </div>
        <Provenance p={un.data.provenance} />
      </>}
    </div>
  )
}
