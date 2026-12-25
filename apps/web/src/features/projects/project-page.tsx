import { useMutation, useQuery } from "@tanstack/react-query"
import { Trash2, Upload } from "lucide-react"
import { useRef, useState } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"
import { ConfirmButton } from "@/components/confirm-button"
import { Empty, ErrorMessage, Loaded } from "@/components/feedback"
import { Field } from "@/components/field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { bytes, dateTime, timeAgo } from "@/lib/format"
import { PROJECT_TYPES, ROLES, seesEveryProject } from "@/lib/labels"
import { area, areaUnit, coordinates } from "@/lib/units"
import { ApiError, call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"

type Project = Schemas["ProjectDetailOut"]
const MAX_BYTES = 50 * 1024 * 1024

export function ProjectPage() {
  const { projectId = "" } = useParams()
  const project = useQuery(queries.project(projectId))
  return <Loaded query={project}>{(data) => <Details project={data} />}</Loaded>
}

function Details({ project }: { project: Project }) {
  const archived = project.archived_at !== null
  const can = (action: Schemas["Action"]) => project.permissions.includes(action)
  const path = { params: { path: { project_id: project.id } } }
  const archive = useAction(() => call(http.POST("/api/v1/projects/{project_id}/archive", path)), "Project archived")
  const restore = useAction(() => call(http.POST("/api/v1/projects/{project_id}/restore", path)), "Project restored")

  return (
    <>
      <div className="grid gap-3">
        <Link
          to={`/o/${project.organization_id}/projects`}
          className="text-primary justify-self-start font-medium hover:underline"
        >
          All projects
        </Link>
        <PageHeader
          title={project.name}
          intro={
            <span className="inline-flex flex-wrap items-center gap-2">
              {PROJECT_TYPES[project.type].short}
              {archived && <Badge variant="secondary">Archived</Badge>}
            </span>
          }
        >
          {!archived && can("edit") && <EditDetails project={project} />}
          {!archived && can("archive") && (
            <ConfirmButton
              question={`Archive ${project.name}?`}
              consequence="It becomes read-only and leaves the project list. You can restore it at any time."
              confirm="Archive project"
              onConfirm={() => archive.mutate()}
              disabled={archive.isPending}
            >
              Archive project
            </ConfirmButton>
          )}
          {archived && can("archive") && (
            <Button disabled={restore.isPending} onClick={() => restore.mutate()}>
              Restore project
            </Button>
          )}
        </PageHeader>
        {project.description && <p className="max-w-prose break-words whitespace-pre-line">{project.description}</p>}
      </div>
      <Plot project={project} canEdit={!archived && can("edit")} />
      <Designs project={project} canEdit={!archived && can("edit")} />
      <Stations project={project} />
      <section className="grid gap-3" aria-labelledby="interventions">
        <h2 id="interventions">Interventions</h2>
        <div className="bg-card flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg border p-5">
          <p className="mr-auto max-w-prose">Whether trees, a cool roof or a shade really cooled the place, checked against a station where nothing changed.</p>
          <Button asChild variant="outline">
            <Link to={`/o/${project.organization_id}/projects/${project.id}/interventions`}>Open interventions</Link>
          </Button>
        </div>
      </section>
      <section className="grid gap-3" aria-labelledby="city">
        <h2 id="city">City heat</h2>
        <div className="bg-card flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg border p-5">
          <p className="mr-auto max-w-prose">How hot the ground gets around the project and across its city, from satellite images.</p>
          <Button asChild variant="outline">
            <Link to={`/o/${project.organization_id}/projects/${project.id}/city`}>Open city heat</Link>
          </Button>
        </div>
      </section>
      <section className="grid gap-3" aria-labelledby="reports">
        <h2 id="reports">Reports</h2>
        <div className="bg-card flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg border p-5">
          <p className="mr-auto max-w-prose">A PDF of the site, the designs and what the studies found, with the methods and assumptions behind it.</p>
          <Button asChild variant="outline">
            <Link to={`/o/${project.organization_id}/projects/${project.id}/reports`}>Open reports</Link>
          </Button>
        </div>
      </section>
      <div className="grid items-start gap-8 lg:grid-cols-[3fr_2fr]">
        <Files project={project} canEdit={!archived && can("edit")} />
        <People project={project} canAssign={!archived && can("assign")} />
      </div>
    </>
  )
}

function Plot({ project, canEdit }: { project: Project; canEdit: boolean }) {
  const site = useQuery(queries.site(project.id))
  const map = `/o/${project.organization_id}/projects/${project.id}/map`
  return (
    <section className="grid gap-3" aria-labelledby="plot">
      <h2 id="plot">Plot</h2>
      <Loaded query={site}>
        {(saved) => (
          <div className="bg-card flex flex-wrap items-center gap-x-10 gap-y-4 rounded-lg border p-5">
            {saved ? (
              <dl className="mr-auto flex flex-wrap gap-x-10 gap-y-3">
                <div>
                  <dt className="text-muted-foreground">Area</dt>
                  <dd className="text-xl font-semibold">{area(saved.measurements.area_m2, areaUnit())}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Middle</dt>
                  <dd className="text-xl font-semibold">{coordinates(saved.measurements.center as [number, number])}</dd>
                </div>
              </dl>
            ) : (
              <p className="mr-auto max-w-prose">
                {canEdit ? "Mark out the land first. Everything else is placed on it." : "Nobody has added the plot yet."}
              </p>
            )}
            <Button asChild variant={saved || !canEdit ? "outline" : "default"}>
              <Link to={map}>{saved || !canEdit ? "Open site map" : "Add the plot"}</Link>
            </Button>
          </div>
        )}
      </Loaded>
    </section>
  )
}

function Designs({ project, canEdit }: { project: Project; canEdit: boolean }) {
  const navigate = useNavigate()
  const designs = useQuery(queries.designs(project.id))
  const site = useQuery(queries.site(project.id))
  const path = { project_id: project.id }
  const link = (id: string) => `/o/${project.organization_id}/projects/${project.id}/designs/${id}`
  const create = useMutation({
    mutationFn: (body: Schemas["DesignIn"]) => call(http.POST("/api/v1/projects/{project_id}/designs", { params: { path }, body })),
    onSuccess: (made) => void navigate(link(made.id)),
    onError: (error) => toast.error(error.message),
  })
  const archive = useAction(
    ({ id, archived }: { id: string; archived: boolean }) =>
      call(http.PATCH("/api/v1/projects/{project_id}/designs/{design_id}", { params: { path: { ...path, design_id: id } }, body: { archived } })),
    "Design updated",
  )
  const nextName = (count: number) => (count < 26 ? `Option ${String.fromCharCode(65 + count)}` : `Option ${count + 1}`)
  return (
    <section className="grid gap-3" aria-labelledby="designs">
      <Loaded query={designs}>
        {({ items, total }) => (
          <>
            <div className="flex items-center justify-between gap-3">
              <h2 id="designs" className="mr-auto">Designs</h2>
              {items.some((d) => !d.archived_at) && (
                <Button asChild variant="outline"><Link to={`/o/${project.organization_id}/projects/${project.id}/compare`}>Compare designs</Link></Button>
              )}
              {canEdit && site.data && (
                <Button variant={total ? "outline" : "default"} disabled={create.isPending} onClick={() => create.mutate({ name: nextName(total) })}>
                  New design
                </Button>
              )}
            </div>
            {items.length === 0 ? (
              <p className="text-muted-foreground">
                {site.data ? "Nobody has started a design yet." : "Designs are placed on the plot, so add that first."}
              </p>
            ) : (
              <ul className="bg-card divide-y rounded-lg border">
                {items.map((design) => (
                  <li key={design.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
                    <span className="mr-auto grid">
                      <Link to={link(design.id)} className="text-primary font-medium hover:underline">
                        {design.name}
                      </Link>
                      <span className="text-muted-foreground text-sm">
                        Version {design.revision}, saved {dateTime(design.saved_at)}
                        {design.saved_by && ` by ${design.saved_by}`}
                        {design.archived_at && ". Archived"}
                      </span>
                    </span>
                    {canEdit && (
                      <>
                        <Button variant="ghost" size="sm" disabled={create.isPending} aria-label={`Copy ${design.name}`} onClick={() => create.mutate({ name: `${design.name}, copy`, copy_of: design.id })}>
                          Copy
                        </Button>
                        <Button variant="ghost" size="sm" aria-label={`${design.archived_at ? "Restore" : "Archive"} ${design.name}`} onClick={() => archive.mutate({ id: design.id, archived: !design.archived_at })}>
                          {design.archived_at ? "Restore" : "Archive"}
                        </Button>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Loaded>
    </section>
  )
}

function Stations({ project }: { project: Project }) {
  const stations = useQuery(queries.stations(project.id))
  return (
    <section className="grid gap-3" aria-labelledby="stations">
      <h2 id="stations">Stations</h2>
      <Loaded query={stations}>
        {({ items }) => {
          const used = items.filter((s) => s.state !== "retired")
          const online = used.filter((s) => s.state === "online").length
          return (
            <div className="bg-card flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg border p-5">
              <p className="mr-auto max-w-prose">
                {used.length > 0 ? <span className="text-xl font-semibold">{`${online} of ${used.length} online`}</span> : "Sensors on site show how a building performs once it stands."}
              </p>
              <Button asChild variant="outline">
                <Link to={`/o/${project.organization_id}/projects/${project.id}/stations`}>Open stations</Link>
              </Button>
            </div>
          )
        }}
      </Loaded>
    </section>
  )
}

function EditDetails({ project }: { project: Project }) {
  const [open, setOpen] = useState(false)
  const save = useMutation({
    mutationFn: (body: Schemas["ProjectPatch"]) =>
      call(http.PATCH("/api/v1/projects/{project_id}", { params: { path: { project_id: project.id } }, body })),
    onSuccess: () => {
      setOpen(false)
      toast.success("Changes saved")
    },
  })
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        save.reset()
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline">Edit details</Button>
      </DialogTrigger>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            const form = new FormData(event.currentTarget)
            save.mutate({ name: String(form.get("name")), description: String(form.get("description")) })
          }}
        >
          <DialogHeader>
            <DialogTitle>Edit details</DialogTitle>
            <DialogDescription>Everyone on the project sees these.</DialogDescription>
          </DialogHeader>
          <ErrorMessage error={save.error} />
          <Field label="Project name" name="name" defaultValue={project.name} maxLength={160} required />
          <div className="grid gap-1.5">
            <Label htmlFor="edit-description">Description</Label>
            <Textarea
              id="edit-description"
              name="description"
              rows={5}
              maxLength={5000}
              defaultValue={project.description}
            />
          </div>
          <DialogFooter>
            <Button type="submit" disabled={save.isPending}>
              Save changes
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function Files({ project, canEdit }: { project: Project; canEdit: boolean }) {
  const project_id = project.id
  const files = useQuery(queries.files(project_id))
  const picker = useRef<HTMLInputElement>(null)
  const upload = useAction(async (file: File) => {
    if (file.size > MAX_BYTES) throw new ApiError(413, "This file is too large. Files can be up to 50 MB.")
    const form = new FormData()
    form.append("file", file)
    await call(
      http.POST("/api/v1/projects/{project_id}/files", {
        params: { path: { project_id } },
        body: { file: "" }, // typed as text by the API description; the serializer below sends the real file
        bodySerializer: () => form,
      }),
    )
  }, "File uploaded")
  const remove = useAction(
    (file_id: string) =>
      call(http.DELETE("/api/v1/projects/{project_id}/files/{file_id}", { params: { path: { project_id, file_id } } })),
    "File deleted",
  )

  return (
    <section className="grid gap-3" aria-labelledby="files">
      <div className="flex min-h-9 items-center justify-between gap-3">
        <h2 id="files">Files</h2>
        {canEdit && (
          <>
            <input
              ref={picker}
              type="file"
              hidden
              data-testid="file-picker"
              accept=".pdf,.png,.jpg,.jpeg,.csv,.geojson,.epw"
              onChange={(event) => {
                const file = event.target.files?.[0]
                event.target.value = "" // so the same file can be picked again after an error
                if (file) upload.mutate(file)
              }}
            />
            <Button variant="outline" disabled={upload.isPending} onClick={() => picker.current?.click()}>
              <Upload aria-hidden />
              {upload.isPending ? "Uploading" : "Upload file"}
            </Button>
          </>
        )}
      </div>
      <Loaded query={files}>
        {({ items }) =>
          items.length === 0 ? (
            <Empty title="No files yet">
              {canEdit && "Add drawings, photos, sensor logs or weather files: PDF, PNG, JPEG, CSV, GeoJSON or EPW, up to 50 MB."}
            </Empty>
          ) : (
            <div className="bg-card overflow-hidden rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Size</TableHead>
                    <TableHead className="hidden sm:table-cell">Added</TableHead>
                    {canEdit && (
                      <TableHead>
                        <span className="sr-only">Actions</span>
                      </TableHead>
                    )}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((file) => (
                    <TableRow key={file.id}>
                      <TableCell className="max-w-56 whitespace-normal">
                        <a
                          href={`/api/v1/projects/${project_id}/files/${file.id}/download`}
                          className="text-primary font-medium break-all hover:underline"
                        >
                          {file.name}
                        </a>
                      </TableCell>
                      <TableCell>{bytes(file.size_bytes)}</TableCell>
                      <TableCell className="hidden sm:table-cell">
                        <time dateTime={file.created_at} title={dateTime(file.created_at)}>
                          {timeAgo(file.created_at)}
                        </time>
                        {file.uploaded_by && ` by ${file.uploaded_by}`}
                      </TableCell>
                      {canEdit && (
                        <TableCell className="text-right">
                          <ConfirmButton
                            variant="ghost"
                            size="icon"
                            aria-label={`Delete ${file.name}`}
                            question={`Delete ${file.name}?`}
                            consequence="This removes the file for everyone. It can't be undone."
                            confirm="Delete file"
                            onConfirm={() => remove.mutate(file.id)}
                          >
                            <Trash2 aria-hidden />
                          </ConfirmButton>
                        </TableCell>
                      )}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )
        }
      </Loaded>
    </section>
  )
}

function People({ project, canAssign }: { project: Project; canAssign: boolean }) {
  const project_id = project.id
  const assigned = useQuery(queries.projectMembers(project_id))
  const everyone = useQuery({ ...queries.members(project.organization_id), enabled: canAssign })
  const add = useAction(
    (user_id: string) =>
      call(http.PUT("/api/v1/projects/{project_id}/members/{user_id}", { params: { path: { project_id, user_id } } })),
    "Added to the project",
  )
  const remove = useAction(
    (user_id: string) =>
      call(http.DELETE("/api/v1/projects/{project_id}/members/{user_id}", { params: { path: { project_id, user_id } } })),
    "Removed from the project",
  )
  const taken = new Set(assigned.data?.items.map((m) => m.user_id))
  const available = everyone.data?.items.filter((m) => !seesEveryProject(m.role) && !taken.has(m.user_id)) ?? []

  return (
    <section className="grid gap-3" aria-labelledby="people">
      <h2 id="people" className="flex min-h-9 items-center">
        People
      </h2>
      <p className="text-muted-foreground">
        Owners, admins and project managers can open every project. Everyone else needs to be added.
      </p>
      <Loaded query={assigned}>
        {({ items }) => (
          <ul className="divide-y">
            {items.map((member) => (
              <li key={member.user_id} className="flex items-center gap-3 py-2">
                <span className="mr-auto grid min-w-0">
                  <span className="truncate font-medium">{member.name}</span>
                  <span className="text-muted-foreground">{ROLES[member.role].label}</span>
                </span>
                {canAssign && (
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Remove ${member.name}`}
                    onClick={() => remove.mutate(member.user_id)}
                  >
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      {canAssign && available.length > 0 && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            add.mutate(String(new FormData(event.currentTarget).get("person")))
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor="person">Add someone</Label>
            <NativeSelect id="person" name="person" className="bg-card">
              {available.map((m) => (
                <NativeSelectOption key={m.user_id} value={m.user_id}>
                  {m.name} ({m.email})
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <Button type="submit" variant="outline" disabled={add.isPending}>
            Add
          </Button>
        </form>
      )}
    </section>
  )
}
