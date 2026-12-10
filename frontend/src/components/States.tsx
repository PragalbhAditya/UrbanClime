export function Loading({ what }: { what: string }) {
  return (
    <div role="status" className="flex items-center gap-3 p-4 text-sm text-(--ink-2)">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-(--river) border-t-transparent motion-reduce:animate-none" aria-hidden />
      {what}
    </div>
  )
}

export function ErrorBox({ title, message, onRetry }: { title: string; message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="m-3 rounded-md border border-(--err-rule)/40 bg-(--err-bg) p-3 text-sm text-(--err-ink)">
      <p className="font-semibold">{title}</p>
      <p className="mt-1">{message}</p>
      {onRetry && <button className="uc-btn mt-2" onClick={onRetry}>Try again</button>}
    </div>
  )
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="m-3 rounded-md border border-dashed border-(--rule) p-4 text-sm text-(--ink-2)">{children}</div>
}
