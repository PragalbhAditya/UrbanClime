export function Loading({ what }: { what: string }) {
  return (
    <div role="status" className="flex items-center gap-3 p-4 text-sm text-[#3D4456]">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#2F6690] border-t-transparent motion-reduce:animate-none" aria-hidden />
      {what}
    </div>
  )
}

export function ErrorBox({ title, message, onRetry }: { title: string; message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="m-3 rounded-md border border-[#C9372C]/40 bg-[#FDF1EF] p-3 text-sm text-[#6E1D16]">
      <p className="font-semibold">{title}</p>
      <p className="mt-1">{message}</p>
      {onRetry && <button className="uc-btn mt-2" onClick={onRetry}>Try again</button>}
    </div>
  )
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="m-3 rounded-md border border-dashed border-[#B9C0CC] p-4 text-sm text-[#3D4456]">{children}</div>
}
