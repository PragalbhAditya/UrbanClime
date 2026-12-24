import { useQuery } from "@tanstack/react-query"
import { Link, Navigate, Outlet, useLocation, type Location } from "react-router"
import { Loaded } from "@/components/feedback"
import { AccountLayout } from "@/layouts/account-layout"
import { queries } from "@/services/queries"
import { SessionContext, useSession } from "@/services/session"

/** Remembers where you were going in browser history, never in the address, so links can't redirect you. */
type Return = { from?: Location } | null

export function RequireSession() {
  const me = useQuery(queries.me())
  const location = useLocation()
  if (me.data) {
    return (
      <SessionContext value={me.data}>
        <Outlet />
      </SessionContext>
    )
  }
  if (me.data === null) return <Navigate to="/sign-in" replace state={{ from: location } satisfies Return} />
  return (
    <main className="mx-auto max-w-4xl p-10">
      <Loaded query={me}>{() => null}</Loaded>
    </main>
  )
}

/** Sign-in and registration. Once there is a session, continue to where you were going. */
export function SignedOutOnly() {
  const me = useQuery(queries.me())
  const state = useLocation().state as Return
  return me.data ? <Navigate to={state?.from ?? "/"} replace /> : <Outlet />
}

export function Home() {
  const first = useSession().organizations[0]
  return <Navigate to={first ? `/o/${first.id}` : "/new-organization"} replace />
}

export function NotFound() {
  return (
    <AccountLayout title="Page not found" intro="It may have moved, or you may not have access to it.">
      <Link to="/" className="text-primary font-medium underline underline-offset-4">
        Go to your dashboard
      </Link>
    </AccountLayout>
  )
}
