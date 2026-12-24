import type { UseQueryResult } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"

export function ErrorMessage({ error }: { error: Error | null }) {
  if (!error) return null
  return (
    <Alert variant="destructive">
      <AlertDescription>{error.message}</AlertDescription>
    </Alert>
  )
}

/** Shows a placeholder, an error with a retry, or the loaded data. */
export function Loaded<T>({ query, children }: { query: UseQueryResult<T, Error>; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return children(query.data)
  if (query.isError) {
    return (
      <div className="grid max-w-md justify-items-start gap-3">
        <ErrorMessage error={query.error} />
        <Button variant="outline" onClick={() => void query.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  return (
    <div className="grid gap-3" role="status" aria-label="Loading">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-28 w-full" />
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="border-input grid justify-items-start gap-2 rounded-lg border border-dashed p-5">
      <p className="font-medium">{title}</p>
      {children && <div className="text-muted-foreground max-w-prose">{children}</div>}
    </div>
  )
}
