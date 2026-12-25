import { useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { Link } from "react-router"
import { Empty, Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { ProjectTable } from "@/features/projects/project-table"
import { bytes, dateTime, timeAgo } from "@/lib/format"
import { createsProjects, PROJECT_TYPES, ROLES } from "@/lib/labels"
import type { Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { useOrganization } from "@/services/session"

export function Dashboard() {
  const { id, name, role } = useOrganization()
  const board = useQuery(queries.dashboard(id))
  const canCreate = createsProjects(role)
  return (
    <>
      <PageHeader title={name}>
        {canCreate && (
          <Button asChild>
            <Link to={`/o/${id}/projects/new`}>
              <Plus aria-hidden />
              New project
            </Link>
          </Button>
        )}
      </PageHeader>
      <Loaded query={board}>
        {(data) => (
          <>
            <Figures data={data} />
            <div className="grid items-start gap-8 lg:grid-cols-[3fr_2fr]">
              <section className="grid gap-3" aria-labelledby="recent-projects">
                <h2 id="recent-projects">Recent projects</h2>
                {data.recent_projects.length > 0 ? (
                  <ProjectTable projects={data.recent_projects} />
                ) : (
                  <Empty title={canCreate ? "Start your first project" : "No active projects"}>
                    {canCreate ? (
                      <ul className="grid gap-1">
                        {Object.entries(PROJECT_TYPES).map(([type, { label }]) => (
                          <li key={type}>
                            <Link
                              to={`/o/${id}/projects/new?type=${type}`}
                              className="text-primary font-medium hover:underline"
                            >
                              {label}
                            </Link>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      "Projects appear here once someone adds you to them."
                    )}
                  </Empty>
                )}
              </section>
              <div className="grid gap-8">
                <section className="grid gap-3" aria-labelledby="recent-reports">
                  <h2 id="recent-reports">Recent reports</h2>
                  <Reports organization={id} reports={data.recent_reports} />
                </section>
                <section className="grid gap-3" aria-labelledby="recent-activity">
                  <h2 id="recent-activity">Recent activity</h2>
                  <Activity events={data.recent_activity} />
                </section>
              </div>
            </div>
          </>
        )}
      </Loaded>
    </>
  )
}

function Figures({ data }: { data: Schemas["DashboardOut"] }) {
  const figures = [
    ["Active projects", data.projects_active],
    ["Archived projects", data.projects_archived],
    ["People", data.members],
    ["Simulations finished", data.simulations_completed],
    ["Stations online", `${data.stations_online} of ${data.stations}`],
    ["Files stored", bytes(data.storage_bytes)],
    ...(data.pending_invitations === null ? [] : [["Pending invitations", data.pending_invitations]]),
  ] as const
  return (
    <dl className="bg-card grid grid-cols-2 gap-x-6 gap-y-4 rounded-lg border p-5 sm:flex sm:flex-wrap sm:justify-between">
      {figures.map(([label, value]) => (
        <div key={label} className="flex flex-col-reverse">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="text-2xl leading-tight font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Reports({ organization, reports }: { organization: string; reports: Schemas["RecentReportOut"][] }) {
  if (reports.length === 0) return <Empty title="No reports yet">Make one from a project's page.</Empty>
  return (
    <ul className="grid gap-3">
      {reports.map((report) => (
        <li key={report.id} className="grid">
          <Link to={`/o/${organization}/projects/${report.project_id}/reports`} className="text-primary font-medium break-words hover:underline">{report.title}</Link>
          <span className="text-muted-foreground text-sm break-words">{report.project_name}, <time dateTime={report.finished_at} title={dateTime(report.finished_at)}>{timeAgo(report.finished_at)}</time></span>
        </li>
      ))}
    </ul>
  )
}

type Detail = Record<string, string | undefined>
const roleName = (role = "") => (ROLES[role as Schemas["Role"]]?.label ?? role).toLowerCase()

const SENTENCES: Record<string, (d: Detail) => string> = {
  "organization.created": (d) => `created ${d.name}`,
  "organization.renamed": (d) => `renamed the organization to ${d.name}`,
  "invitation.created": (d) => `invited ${d.email} as ${roleName(d.role)}`,
  "invitation.accepted": (d) => `joined as ${roleName(d.role)}`,
  "invitation.revoked": (d) => `withdrew the invitation to ${d.email}`,
  "subscription.requested": (d) => `asked for the plan ${d.name}`,
  "subscription.changed": (d) => `put the organization on the plan ${d.name}`,
  "billing.invoice_recorded": (d) => `recorded the invoice ${d.number}`,
  "billing.payment_recorded": (d) => `recorded the payment ${d.number}`,
  "billing.record_voided": (d) => `marked ${d.number} void`,
  "member.role_changed": (d) => `changed ${d.name} from ${roleName(d.before)} to ${roleName(d.after)}`,
  "member.removed": (d) => `removed ${d.name}`,
  "member.left": () => "left the organization",
  "project.created": (d) => `created ${d.name}`,
  "project.plot_saved": (d) => `saved the plot of ${d.name}`,
  "project.surroundings_changed": (d) => `changed the surroundings of ${d.name}`,
  "design.created": (d) => `started the design ${d.name}`,
  "design.saved": (d) => `saved the design ${d.name}`,
  "design.archived": (d) => `archived the design ${d.name}`,
  "design.restored": (d) => `restored the design ${d.name}`,
  "comparison.settings_changed": () => "changed the prices and limits of a project",
  "simulation.started": (d) => `started a simulation of ${d.name}`,
  "heat_map.started": (d) => `started the city heat study ${d.name}`,
  "report.started": (d) => `made the report ${d.name}`,
  "library.material_added": (d) => `added the material ${d.name}`,
  "library.construction_added": (d) => `added ${d.name} to the library`,
  "project.edited": (d) => `edited ${d.name}`,
  "project.archived": (d) => `archived ${d.name}`,
  "project.restored": (d) => `restored ${d.name}`,
  "project.member_added": (d) => `added ${d.person} to ${d.name}`,
  "project.member_removed": (d) => `removed someone from ${d.name}`,
  "device.registered": (d) => `added the station ${d.name} to ${d.project}`,
  "device.changed": (d) => `changed the station ${d.name}`,
  "device.calibrated": (d) => `calibrated the station ${d.name}`,
  "device.key_changed": (d) => `made a new key for the station ${d.name}`,
  "device.retired": (d) => `retired the station ${d.name}`,
  "intervention.added": (d) => `recorded the intervention ${d.name} in ${d.project}`,
  "intervention.changed": (d) => `changed the intervention ${d.name}`,
  "intervention.deleted": (d) => `deleted the intervention ${d.name} from ${d.project}`,
  "file.uploaded": (d) => `uploaded ${d.name} to ${d.project}`,
  "file.deleted": (d) => `deleted ${d.name} from ${d.project}`,
}

function Activity({ events }: { events: Schemas["ActivityOut"][] }) {
  if (events.length === 0) return <Empty title="Nothing yet">Changes you make show up here.</Empty>
  return (
    <ul className="grid gap-3">
      {events.map((event) => (
        <li key={event.id} className="grid">
          <span className="break-words">
            <span className="font-medium">{event.user_name ?? "Someone"}</span>{" "}
            {SENTENCES[event.action]?.(event.detail as Detail) ?? event.action}
          </span>
          <time className="text-muted-foreground text-sm" dateTime={event.created_at} title={dateTime(event.created_at)}>
            {timeAgo(event.created_at)}
          </time>
        </li>
      ))}
    </ul>
  )
}
