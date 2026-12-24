import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "react-router"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { AccountLayout } from "@/layouts/account-layout"
import { call, http, type Schemas } from "@/services/api"

export function NewOrganization() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const create = useMutation({
    mutationFn: (body: Schemas["OrganizationIn"]) => call(http.POST("/api/v1/organizations", { body })),
    onSuccess: async (organization) => {
      await client.invalidateQueries({ queryKey: ["me"] }) // the organization has to be known before it opens
      await navigate(`/o/${organization.id}`, { replace: true })
    },
  })
  return (
    <AccountLayout title="Create an organization" intro="Projects and people belong to an organization. You'll own this one.">
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          create.mutate({ name: String(new FormData(event.currentTarget).get("name")) })
        }}
      >
        <ErrorMessage error={create.error} />
        <Field label="Organization name" name="name" autoComplete="organization" maxLength={120} required />
        <Button type="submit" size="lg" disabled={create.isPending}>
          Create organization
        </Button>
        <Link to="/" className="text-primary font-medium underline underline-offset-4">
          Back to your dashboard
        </Link>
      </form>
    </AccountLayout>
  )
}
