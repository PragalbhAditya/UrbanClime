import { Link } from "react-router"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { dateTime, timeAgo } from "@/lib/format"
import { PROJECT_TYPES } from "@/lib/labels"
import type { Schemas } from "@/services/api"

export function ProjectTable({ projects }: { projects: Schemas["ProjectOut"][] }) {
  return (
    <div className="bg-card overflow-hidden rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Project</TableHead>
            <TableHead className="hidden sm:table-cell">Type</TableHead>
            <TableHead>Last changed</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {projects.map((p) => (
            <TableRow key={p.id}>
              <TableCell className="max-w-64 whitespace-normal">
                <Link
                  to={`/o/${p.organization_id}/projects/${p.id}`}
                  className="text-primary font-medium break-words hover:underline"
                >
                  {p.name}
                </Link>
              </TableCell>
              <TableCell className="hidden sm:table-cell">{PROJECT_TYPES[p.type].short}</TableCell>
              <TableCell>
                <time dateTime={p.updated_at} title={dateTime(p.updated_at)}>
                  {timeAgo(p.updated_at)}
                </time>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
