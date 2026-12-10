import { useState } from 'react'
import type { GridInfo } from '../backend/types'
import type { V2 } from '../backend/v2'
import { Page, Section, Segmented } from '../components/Ui'

export type Theme = 'dark' | 'light' | 'system'
const THEME_KEY = 'urbanclime.theme'
export const storedTheme = (): Theme => (localStorage.getItem(THEME_KEY) as Theme | null) ?? 'dark'
export function applyTheme(t: Theme) {
  const light = t === 'light' || (t === 'system' && matchMedia('(prefers-color-scheme: light)').matches)
  document.documentElement.dataset.theme = light ? 'light' : 'dark'
}

export function SettingsView({ grid, v2, savedCount, clearSaved }: { grid: GridInfo; v2: V2 | null; savedCount: number; clearSaved: () => void }) {
  const [theme, setTheme] = useState<Theme>(storedTheme)
  const [cleared, setCleared] = useState(false)
  return (
    <Page title="Settings" lede="How the app looks, what it is connected to, and what it keeps in this browser.">
      <Section title="Appearance">
        <div className="max-w-sm">
          <Segmented name="theme" value={theme} onChange={t => { setTheme(t); localStorage.setItem(THEME_KEY, t); applyTheme(t) }}
            options={[['dark', 'Dark'], ['light', 'Light'], ['system', 'Match system']]} />
        </div>
        <p className="mt-2 text-xs text-(--ink-2)">Map colours do not change with the theme: temperature, index and change scales stay the same so screenshots compare.</p>
      </Section>
      <Section title="Connection">
        <dl className="grid grid-cols-[10rem_1fr] gap-x-3 gap-y-1">
          <dt className="text-(--ink-2)">Running as</dt><dd>{v2 ? `UrbanClime server at ${v2.base}` : 'In-browser demo (no server; synthetic city computed on this device)'}</dd>
          <dt className="text-(--ink-2)">Data</dt><dd>{grid.sourceLabel}</dd>
          <dt className="text-(--ink-2)">Area</dt><dd>{grid.placeName}, {grid.ny} × {grid.nx} cells of {grid.cellSizeM} m</dd>
          <dt className="text-(--ink-2)">Run</dt><dd className="font-mono">{grid.runId}</dd>
          <dt className="text-(--ink-2)">ML correction</dt><dd>{grid.ml.shipped ? 'In use' : 'Not in use'}: {grid.ml.reason}</dd>
        </dl>
      </Section>
      <Section title="AI assistant">
        <p>The assistant runs on the server. With Anthropic credentials on the server (sign in there with <code className="rounded bg-(--sunken) px-1">ant auth login</code>, or set <code className="rounded bg-(--sunken) px-1">ANTHROPIC_API_KEY</code>), it answers with Claude, grounded in this run's computed facts; without one it uses a rule-based engine over the same facts. Keys are never entered or stored in the browser.</p>
      </Section>
      <Section title="Saved in this browser">
        <p>{savedCount} saved what-if scenario{savedCount === 1 ? '' : 's'} for this area. They hold only the request (intervention, intensity, polygon) and are re-run when you return.</p>
        <button className="uc-btn mt-2" disabled={!savedCount} onClick={() => { clearSaved(); setCleared(true) }}>Delete saved scenarios</button>
        {cleared && !savedCount && <p className="mt-1 text-xs text-(--ink-2)" role="status">Saved scenarios deleted.</p>}
      </Section>
    </Page>
  )
}
