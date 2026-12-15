export type Theme = 'dark' | 'light'
const KEY = 'urbanclime.theme'

/** Dark by default; an older stored 'system' still follows the OS. */
export function applyTheme(t: string | null = localStorage.getItem(KEY)): Theme {
  const light = t === 'light' || (t === 'system' && matchMedia('(prefers-color-scheme: light)').matches)
  document.documentElement.dataset.theme = light ? 'light' : 'dark'
  return light ? 'light' : 'dark'
}
export function toggleTheme(current: Theme): Theme {
  const next = current === 'light' ? 'dark' : 'light'
  localStorage.setItem(KEY, next)
  return applyTheme(next)
}
