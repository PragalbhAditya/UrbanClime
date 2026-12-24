import { useMutation } from "@tanstack/react-query"
import { useNavigate, useSearchParams } from "react-router"
import { Empty, ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { createsProjects, PROJECT_TYPES } from "@/lib/labels"
import { call, http, type Schemas } from "@/services/api"
import { useOrganization } from "@/services/session"

export function NewProject() {
  const { id: organization_id, role } = useOrganization()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const wanted = params.get("type") ?? ""
  const create = useMutation({
    mutationFn: (body: Schemas["ProjectIn"]) =>
      call(http.POST("/api/v1/organizations/{organization_id}/projects", { params: { path: { organization_id } }, body })),
    onSuccess: (project) => navigate(`/o/${organization_id}/projects/${project.id}`, { replace: true }),
  })

  if (!createsProjects(role)) {
    return <Empty title="You can't create projects here">Ask an owner or admin to change your role.</Empty>
  }
  return (
    <>
      <PageHeader
        title="New project"
        intro="A project keeps its details, files and people together. Design and analysis tools arrive in later releases."
      />
      <form
        className="grid max-w-2xl gap-6"
        onSubmit={(event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          create.mutate({
            name: String(form.get("name")),
            type: form.get("type") as Schemas["ProjectType"],
            description: String(form.get("description")),
          })
        }}
      >
        <ErrorMessage error={create.error} />
        <fieldset className="grid gap-2">
          <legend className="mb-2 font-medium">What are you working on?</legend>
          {Object.entries(PROJECT_TYPES).map(([value, { label, about }], index) => (
            <label
              key={value}
              className="bg-card has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-ring/50 flex cursor-pointer gap-3 rounded-lg border p-3 has-focus-visible:ring-3"
            >
              <input
                type="radio"
                name="type"
                value={value}
                defaultChecked={wanted in PROJECT_TYPES ? value === wanted : index === 0}
                className="accent-primary mt-1 size-4 shrink-0 outline-none"
              />
              <span className="grid">
                <span className="font-medium">{label}</span>
                <span className="text-muted-foreground">{about}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <Field label="Project name" name="name" className="bg-card" maxLength={160} required />
        <div className="grid gap-1.5">
          <Label htmlFor="description">Description (optional)</Label>
          <Textarea id="description" name="description" className="bg-card" rows={4} maxLength={5000} />
        </div>
        <Button type="submit" size="lg" className="justify-self-start" disabled={create.isPending}>
          Create project
        </Button>
      </form>
    </>
  )
}
