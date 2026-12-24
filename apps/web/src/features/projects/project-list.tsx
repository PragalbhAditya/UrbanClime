import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { useDeferredValue } from "react"
import { Link, useSearchParams } from "react-router"
import { Empty, Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { ProjectTable } from "@/features/projects/project-table"
import { createsProjects, PROJECT_TYPES } from "@/lib/labels"
import type { Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { useOrganization } from "@/services/session"

const PAGE = 25

export function ProjectList() {
  const { id, role } = useOrganization()
  const [params, setParams] = useSearchParams()
  const q = params.get("q") ?? ""
  const type = params.get("type") ?? ""
  const archived = params.get("show") === "archived"
  const offset = Math.max(0, Number(params.get("from")) || 0)

  const projects = useQuery({
    ...queries.projects(id, {
      q: useDeferredValue(q),
      type: type in PROJECT_TYPES ? (type as Schemas["ProjectType"]) : undefined,
      archived,
      limit: PAGE,
      offset,
    }),
    placeholderData: keepPreviousData,
  })

  function change(key: string, value: string) {
    setParams(
      (current) => {
        const next = new URLSearchParams(current)
        if (key !== "from") next.delete("from")
        if (value) next.set(key, value)
        else next.delete(key)
        return next
      },
      { replace: true },
    )
  }

  return (
    <>
      <PageHeader title="Projects">
        {createsProjects(role) && (
          <Button asChild>
            <Link to="new">
              <Plus aria-hidden />
              New project
            </Link>
          </Button>
        )}
      </PageHeader>
      <search className="flex flex-wrap gap-3">
        <Input
          type="search"
          aria-label="Search projects by name"
          placeholder="Search by name"
          className="bg-card w-full sm:w-64"
          maxLength={160}
          value={q}
          onChange={(event) => change("q", event.target.value)}
        />
        <NativeSelect aria-label="Type" className="bg-card" value={type} onChange={(e) => change("type", e.target.value)}>
          <NativeSelectOption value="">All types</NativeSelectOption>
          {Object.entries(PROJECT_TYPES).map(([value, { short }]) => (
            <NativeSelectOption key={value} value={value}>
              {short}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <NativeSelect
          aria-label="Status"
          className="bg-card"
          value={archived ? "archived" : ""}
          onChange={(e) => change("show", e.target.value)}
        >
          <NativeSelectOption value="">Active</NativeSelectOption>
          <NativeSelectOption value="archived">Archived</NativeSelectOption>
        </NativeSelect>
      </search>
      <Loaded query={projects}>
        {({ items, total }) =>
          items.length === 0 ? (
            <Empty title={q || type ? "No projects match" : archived ? "Nothing is archived" : "No projects yet"}>
              {q || type
                ? "Try another name or type."
                : createsProjects(role)
                  ? "Create a project to keep its details, files and people together."
                  : "Projects appear here once someone adds you to them."}
            </Empty>
          ) : (
            <div className="grid gap-3">
              <ProjectTable projects={items} />
              {total > PAGE && (
                <div className="flex items-center gap-3">
                  <span className="text-muted-foreground mr-auto">
                    {offset + 1} to {offset + items.length} of {total}
                  </span>
                  <Button
                    variant="outline"
                    disabled={offset === 0}
                    onClick={() => change("from", offset > PAGE ? String(offset - PAGE) : "")}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    disabled={offset + PAGE >= total}
                    onClick={() => change("from", String(offset + PAGE))}
                  >
                    Next
                  </Button>
                </div>
              )}
            </div>
          )
        }
      </Loaded>
    </>
  )
}
