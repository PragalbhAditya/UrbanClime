import { describe, expect, it } from 'vitest'
import { metrics } from './metrics'

describe('metrics', () => {
  it('identical data gives RMSE 0 and R² 1', () => {
    const m = metrics([30, 32, 35], [30, 32, 35])
    expect(m).toEqual({ n: 3, rmse: 0, mae: 0, r2: 1, bias: 0 })
  })
  it('matches hand-computed RMSE, MAE and bias', () => {
    // model − obs = [1, 0, 1, -2]
    const m = metrics([2, 2, 4, 2], [1, 2, 3, 4])
    expect(m.rmse).toBeCloseTo(Math.sqrt(6 / 4), 12)
    expect(m.mae).toBeCloseTo(1, 12)
    expect(m.bias).toBeCloseTo(0, 12)
    // obs mean 2.5, SS_tot = 5, SS_res = 6
    expect(m.r2).toBeCloseTo(1 - 6 / 5, 12)
  })
  it('ignores non-finite pairs', () => {
    expect(metrics([NaN, 1], [1, 1]).n).toBe(1)
    expect(metrics([], []).rmse).toBeNull()
  })
})
