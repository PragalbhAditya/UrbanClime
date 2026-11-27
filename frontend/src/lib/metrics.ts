import type { Metrics } from '../backend/types'

/** RMSE, MAE, R² and bias (model − observed), computed in code — never typed in. */
export function metrics(model: number[], obs: number[]): Metrics {
  const pairs = model.map((m, i) => [m, obs[i]]).filter(([m, o]) => Number.isFinite(m) && Number.isFinite(o))
  const n = pairs.length
  if (n === 0) return { n: 0, rmse: null, mae: null, r2: null, bias: null }
  const err = pairs.map(([m, o]) => m - o)
  const mean = pairs.reduce((s, [, o]) => s + o, 0) / n
  const ssTot = pairs.reduce((s, [, o]) => s + (o - mean) ** 2, 0)
  const ssRes = err.reduce((s, e) => s + e * e, 0)
  return {
    n,
    rmse: Math.sqrt(ssRes / n),
    mae: err.reduce((s, e) => s + Math.abs(e), 0) / n,
    r2: ssTot > 0 ? 1 - ssRes / ssTot : ssRes === 0 ? 1 : null,
    bias: err.reduce((s, e) => s + e, 0) / n,
  }
}
