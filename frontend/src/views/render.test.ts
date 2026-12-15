// Component rendering without a DOM: react-dom/server renders the same JSX the browser does.
import { createElement as h } from 'react'
import { renderToStaticMarkup as html } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { Legend } from '../components/Legend'
import { HourBars, Table } from '../components/Ui'
import { prettyDate } from '../lib/format'
import { inRing } from './OptimizerPanel'
import { ageAt } from './OverviewView'

describe('components render', () => {
  it('legend: labelled ends, delta note, error prefix', () => {
    const out = html(h(Legend, { scale: { kind: 'delta', min: -2, max: 2 }, title: 'Change', error: '±1.6 °C' }))
    expect(out).toContain('-2.0 °C')
    expect(out).toContain('Blue: cooler')
    expect(out).toMatch(/Accuracy:<\/span> ±1.6 °C/)
    const cats = html(h(Legend, { scale: { kind: 'seq', min: 0, max: 1, cats: [{ label: 'High', rgb: [1, 2, 3] }] }, title: 'HVI', error: '' }))
    expect(cats).toContain('rgb(1,2,3)')
    expect(cats).not.toContain('Accuracy:')
  })
  it('table: headers, numeric columns right-aligned, clickable rows focusable', () => {
    const out = html(h(Table, { columns: ['Zone', 'HVI'], rows: [['A', '0.66']], numeric: [1], onRow: () => {} }))
    expect(out).toContain('<th scope="col" class="p-2 font-medium text-right">HVI</th>')
    expect(out).toContain('tabindex="0"')
  })
  it('hour bars, and calendar dates that do not shift with the timezone', () => {
    expect(html(h(HourBars, { values: Array.from({ length: 24 }, (_, i) => i), hour: 14, unit: '°C', label: 'UTCI' }))).toContain('UTCI, by hour, 0.0 to 23.0 °C')
    expect(html(h(HourBars, { values: [NaN], hour: 0, unit: '', label: '' }))).toBe('')
    expect(prettyDate('2025-05-20')).toBe('20 May 2025')
    expect(prettyDate('2024-01-01')).toBe('1 Jan 2024')
  })
})

describe('view helpers', () => {
  it('inRing: point in a square, outside, and in a concave notch', () => {
    const sq: [number, number][] = [[0, 0], [0, 2], [2, 2], [2, 0]]
    expect(inRing([1, 1], sq)).toBe(true)
    expect(inRing([3, 1], sq)).toBe(false)
    const u: [number, number][] = [[0, 0], [0, 3], [3, 3], [3, 2], [1, 2], [1, 1], [3, 1], [3, 0]]   // [lat, lng]: a U open to the north
    expect(inRing([2, 1.5], u)).toBe(false)      // in the notch
    expect(inRing([2, 0.5], u)).toBe(true)       // in the left arm
  })
  it('ageAt: dates, years, ranges, missing', () => {
    expect(ageAt('2024-06-09T04:47:49Z', '2024-06-09')).toBe('same day')
    expect(ageAt('2024-06-07 (+48 h spin-up)', '2024-06-09')).toBe('2 days before')
    expect(ageAt('2021', '2024-06-09')).toBe('3 years before')
    expect(ageAt('2015-2020 census-based', '2024-06-09')).toBe('4 years before')
    expect(ageAt(undefined, '2024-06-09')).toBe('–')
  })
})
