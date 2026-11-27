import { describe, expect, it } from 'vitest'
import { CsvError, istHour, parseLoggerCsv } from './csv'

const good = `# height_m=2.0
# shield=passive radiation shield
logger_id,lat,lon,timestamp,temp_c
L1,25.61,85.14,2025-05-20T14:00:00+05:30,41.2
L1,25.61,85.14,2025-05-20 15:00,40.8
L2,25.59,85.16,2025-05-20T09:30:00Z,38.5
`

describe('logger CSV parser', () => {
  it('accepts good rows, metadata and IST default timezone', () => {
    const p = parseLoggerCsv(good)
    expect(p.rows).toHaveLength(3)
    expect(p.rejected).toHaveLength(0)
    expect(p.meta).toEqual({ height_m: '2.0', shield: 'passive radiation shield' })
    expect(istHour(p.rows[1].time)).toBe(15)
    expect(istHour(p.rows[2].time)).toBe(15)
  })
  it('rejects a bad header with its line number', () => {
    try { parseLoggerCsv('# note=x\nid,when,temp\n1,2,3\n'); throw new Error('should throw') } catch (e) {
      expect(e).toBeInstanceOf(CsvError)
      expect((e as CsvError).line).toBe(2)
      expect((e as Error).message).toContain('logger_id')
    }
  })
  it('skips bad lines and reports each with the right line number', () => {
    const text = `logger_id,lat,lon,timestamp,temp_c
L1,25.6,85.1,2025-05-20T10:00:00,30.1
L1,abc,85.1,2025-05-20T11:00:00,30.2
L1,25.6,85.1,yesterday,30.3

L1,25.6,85.1,2025-05-20T12:00:00,99
L1,25.6,85.1,2025-05-20T13:00:00
,25.6,85.1,2025-05-20T14:00:00,31
L1,25.6,85.1,2025-05-20T15:00:00,31.5
`
    const p = parseLoggerCsv(text)
    expect(p.rows).toHaveLength(2)
    expect(p.rejected.map(r => r.line)).toEqual([3, 4, 6, 7, 8])
    expect(p.rejected[0].error).toContain('numbers')
    expect(p.rejected[1].error).toContain('timestamp')
    expect(p.rejected[2].error).toContain('60')
  })
  it('rejects points outside the modelled area and files over 5 MB', () => {
    const p = parseLoggerCsv('logger_id,lat,lon,timestamp,temp_c\nA,25.6,85.1,2025-05-20T10:00:00,30\nB,28.6,77.2,2025-05-20T10:00:00,30\n', [85, 25.5, 85.3, 25.7])
    expect(p.rejected).toEqual([{ line: 3, error: 'Location is outside the modelled area.' }])
    expect(() => parseLoggerCsv('x'.repeat(5 * 1024 * 1024 + 1))).toThrow(/5 MB/)
  })
})
