/** Deterministic seeded randomness for the in-browser synthetic city. */
export function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** Smooth value noise on a coarse lattice, bilinearly interpolated, roughly N(0,1)-scaled. */
export function valueNoise(rng: () => number, ny: number, nx: number, cell: number): Float32Array {
  const gy = Math.ceil(ny / cell) + 2
  const gx = Math.ceil(nx / cell) + 2
  const lattice = Array.from({ length: gy * gx }, () => rng() * 2 - 1)
  const out = new Float32Array(ny * nx)
  for (let i = 0; i < ny; i++) {
    for (let j = 0; j < nx; j++) {
      const y = i / cell
      const x = j / cell
      const y0 = Math.floor(y)
      const x0 = Math.floor(x)
      const fy = y - y0
      const fx = x - x0
      const sy = fy * fy * (3 - 2 * fy)
      const sx = fx * fx * (3 - 2 * fx)
      const v00 = lattice[y0 * gx + x0], v01 = lattice[y0 * gx + x0 + 1]
      const v10 = lattice[(y0 + 1) * gx + x0], v11 = lattice[(y0 + 1) * gx + x0 + 1]
      out[i * nx + j] = 1.7 * ((v00 * (1 - sx) + v01 * sx) * (1 - sy) + (v10 * (1 - sx) + v11 * sx) * sy)
    }
  }
  return out
}
