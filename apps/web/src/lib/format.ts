const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1 })
const absolute = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" })
const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" })

export function bytes(size: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"]
  let step = 0
  while (size >= 1024 && step < units.length - 1) {
    size /= 1024
    step++
  }
  return `${number.format(size)} ${units[step]}`
}

export const dateTime = (iso: string) => absolute.format(new Date(iso))

export function timeAgo(iso: string): string {
  const seconds = (Date.parse(iso) - Date.now()) / 1000
  const steps = [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ] as const
  if (Math.abs(seconds) > 30 * 86_400) return dateTime(iso)
  for (const [unit, length] of steps) {
    if (Math.abs(seconds) >= length) return relative.format(Math.round(seconds / length), unit)
  }
  return "just now"
}

export const expiry = (iso: string) => `${Date.parse(iso) < Date.now() ? "Expired" : "Expires"} ${timeAgo(iso)}`
