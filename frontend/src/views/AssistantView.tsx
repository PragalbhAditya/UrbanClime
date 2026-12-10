import { useRef, useState } from 'react'
import type { Answer, Turn, V2 } from '../backend/v2'
import { ErrorBox } from '../components/States'
import { NeedsServer, Page, Provenance } from '../components/Ui'
import { msg } from '../lib/useLoad'

const ASK = [
  'Which zones are hottest this afternoon, and how sure is the model?',
  'Where should the first cooling money go, and why?',
  'Which neighbourhoods combine high heat with high vulnerability?',
  'How accurate are the surface temperature maps?',
  'What does the model not know?',
]

/** Answers come from the server: Claude grounded in this run's computed facts when the server has an API key,
 *  otherwise a rule-based engine over the same facts. Run citations are checked against the facts server-side. */
export function AssistantView({ v2, date }: { v2: V2 | null; date: string }) {
  const [turns, setTurns] = useState<(Turn & { meta?: Answer })[]>([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const end = useRef<HTMLDivElement>(null)

  async function ask(question: string) {
    const text = question.trim()
    if (!text || !v2 || busy) return
    const history = turns.map(({ role, content }) => ({ role, content }))
    setTurns(t => [...t, { role: 'user', content: text }])
    setQ(''); setBusy(true); setError(null)
    try {
      const a = await v2.ask(text, date, history)
      setTurns(t => [...t, { role: 'assistant', content: a.answer, meta: a }])
    } catch (e) { setError(msg(e)); setTurns(t => t.slice(0, -1)); setQ(text) } finally {
      setBusy(false); requestAnimationFrame(() => end.current?.scrollIntoView({ block: 'end' }))
    }
  }

  return (
    <Page title="UrbanClime Intelligence" lede={`Ask about the modelled day ${date}. Answers use only numbers this app computed (hotspots, HVI, validation, plans, outlook) and cite the run they come from. It does not diagnose, forecast officially, or know anything the model does not.`}>
      {!v2 ? <NeedsServer what="The assistant" /> : <>
        <div className="space-y-3" aria-live="polite" data-testid="chat">
          {!turns.length && (
            <div>
              <p className="text-sm text-(--ink-2)">Start with one of these, or ask your own:</p>
              <ul className="mt-2 flex flex-wrap gap-2">{ASK.map(a => <li key={a}><button className="uc-btn text-left text-xs font-normal" onClick={() => ask(a)}>{a}</button></li>)}</ul>
            </div>
          )}
          {turns.map((t, i) => (
            <div key={i} className={t.role === 'user' ? 'ml-auto max-w-[80%] rounded-md bg-(--select) px-3 py-2 text-sm' : 'max-w-[90%] rounded-md border border-(--rule) bg-(--panel) px-3 py-2 text-sm'}>
              <p className="sr-only">{t.role === 'user' ? 'You asked:' : 'Answer:'}</p>
              <div className="whitespace-pre-wrap leading-relaxed">{t.content}</div>
              {t.meta && (
                <div className="mt-2 space-y-1 border-t border-(--rule-2) pt-2 text-xs text-(--ink-2)" data-testid="answer-meta">
                  <p>{t.meta.engine === 'claude' ? `Claude (${t.meta.model}), grounded in this run's facts.` : 'Rule-based answer from this run\'s facts.'} {t.meta.note}</p>
                  {t.meta.citations.length > 0 && <p>Cites run {t.meta.citations.join(', ')}{t.meta.unverified_citations.length ? '' : ', checked against the facts sent.'}</p>}
                  {t.meta.unverified_citations.length > 0 && <p className="font-semibold text-(--err-ink)">Cites run(s) not in the facts: {t.meta.unverified_citations.join(', ')}. Treat this answer with care.</p>}
                  <Provenance p={t.meta.provenance} />
                </div>
              )}
            </div>
          ))}
          {busy && <p className="text-sm text-(--ink-2)" role="status">Working on it…</p>}
          <div ref={end} />
        </div>
        {error && <ErrorBox title="No answer" message={error} />}
        <form className="sticky bottom-0 flex gap-2 bg-(--paper) py-2" onSubmit={e => { e.preventDefault(); ask(q) }}>
          <label htmlFor="ask" className="sr-only">Your question</label>
          <textarea id="ask" rows={2} maxLength={1000} value={q} onChange={e => setQ(e.target.value)} data-testid="ask"
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(q) } }}
            placeholder="Ask about heat, vulnerability, plans or accuracy" className="flex-1 resize-none rounded-md border border-(--rule) px-3 py-2 text-sm" />
          <button className="uc-btn uc-btn-primary self-end" disabled={busy || !q.trim()}>Ask</button>
          {turns.length > 0 && <button type="button" className="uc-btn self-end" onClick={() => { setTurns([]); setError(null) }}>Clear</button>}
        </form>
      </>}
    </Page>
  )
}
