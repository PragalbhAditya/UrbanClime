import { Building2, ChevronsUpDown, FolderKanban, LayoutDashboard, ReceiptText, ServerCog, LogOut, Plus, UserRound, Users } from "lucide-react"
import { Link, NavLink, Outlet, useNavigate, useParams } from "react-router"
import { Logo } from "@/components/logo"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { NotFound } from "@/features/auth/guards"
import { managesPeople } from "@/lib/labels"
import { call, http } from "@/services/api"
import { useAction } from "@/services/queries"
import { useSession } from "@/services/session"

export function OrganizationLayout() {
  const me = useSession()
  const navigate = useNavigate()
  const { organizationId } = useParams()
  const organization = me.organizations.find((o) => o.id === organizationId)
  const resend = useAction(() => call(http.POST("/api/v1/auth/resend-verification")), `Sent to ${me.email}`)
  const signOut = useAction(async () => {
    await call(http.POST("/api/v1/auth/logout"))
    window.location.assign("/sign-in") // a full load, so nothing of this account stays in memory
  }, "Signed out")

  if (!organization) return <NotFound />
  const base = `/o/${organization.id}`
  const links = [
    { to: base, label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: `${base}/projects`, label: "Projects", icon: FolderKanban },
    { to: `${base}/people`, label: "Organization", icon: Users },
    ...(managesPeople(organization.role) ? [{ to: `${base}/subscription`, label: "Subscription", icon: ReceiptText }] : []),
  ]

  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr] md:grid-cols-[15rem_1fr] md:grid-rows-1">
      <a
        href="#content"
        className="bg-card sr-only z-50 rounded-md p-3 focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <header className="bg-card flex flex-wrap items-center gap-x-4 gap-y-3 border-b p-4 md:sticky md:top-0 md:h-dvh md:flex-col md:items-stretch md:border-r md:border-b-0">
        <Link to={base} className="mr-auto rounded-md md:mb-4">
          <Logo />
        </Link>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" className="max-w-44 justify-between md:max-w-none">
              <span className="truncate">{organization.name}</span>
              <ChevronsUpDown aria-hidden className="text-muted-foreground" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-60">
            <DropdownMenuLabel>Switch organization</DropdownMenuLabel>
            {me.organizations.map((o) => (
              <DropdownMenuItem key={o.id} onSelect={() => void navigate(`/o/${o.id}`)}>
                <Building2 aria-hidden />
                <span className="truncate">{o.name}</span>
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => void navigate("/new-organization")}>
              <Plus aria-hidden />
              Create an organization
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>

        <nav aria-label="Main" className="order-last flex w-full flex-wrap gap-1 md:order-none md:mt-2 md:w-auto md:flex-col">
          {links.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className="text-muted-foreground hover:bg-accent aria-[current=page]:bg-accent aria-[current=page]:text-accent-foreground flex items-center gap-2 rounded-md px-2 py-2 font-medium sm:px-3"
            >
              <Icon aria-hidden className="hidden size-4 sm:block" />
              {label}
            </NavLink>
          ))}
        </nav>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" className="justify-start md:mt-auto" aria-label={`Account: ${me.name}`}>
              <UserRound aria-hidden />
              <span className="hidden truncate sm:block">{me.name}</span>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuLabel className="truncate">{me.email}</DropdownMenuLabel>
            <DropdownMenuItem onSelect={() => void navigate(`${base}/profile`)}>
              <UserRound aria-hidden />
              Your profile
            </DropdownMenuItem>
            {me.is_platform_admin && (
              <DropdownMenuItem onSelect={() => void navigate("/platform")}>
                <ServerCog aria-hidden />
                Run the platform
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onSelect={() => signOut.mutate()}>
              <LogOut aria-hidden />
              Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>

      <div className="min-w-0">
        {!me.email_verified && (
          <div className="bg-secondary flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-6 py-3 md:px-10">
            <p>Verify your email to invite people. We sent a link to {me.email}.</p>
            <Button variant="outline" size="sm" disabled={resend.isPending} onClick={() => resend.mutate()}>
              Send it again
            </Button>
          </div>
        )}
        <main id="content" tabIndex={-1} className="mx-auto grid max-w-6xl gap-8 px-6 py-8 outline-none md:px-10">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
