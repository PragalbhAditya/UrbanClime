import { useMutation } from "@tanstack/react-query"
import { useRef } from "react"
import { toast } from "sonner"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { call, http, type Schemas } from "@/services/api"
import { useSession } from "@/services/session"

export function Profile() {
  const me = useSession()
  const password = useRef<HTMLFormElement>(null)
  const rename = useMutation({
    mutationFn: (body: Schemas["ProfileIn"]) => call(http.PATCH("/api/v1/auth/me", { body })),
    onSuccess: () => toast.success("Changes saved"),
  })
  const change = useMutation({
    mutationFn: (body: Schemas["ChangePasswordIn"]) => call(http.POST("/api/v1/auth/change-password", { body })),
    onSuccess: () => {
      password.current?.reset()
      toast.success("Password changed. Other devices are signed out.")
    },
  })
  return (
    <>
      <PageHeader title="Your profile" intro={me.email} />
      <section className="grid max-w-sm gap-3" aria-labelledby="your-name">
        <h2 id="your-name">Name</h2>
        <form
          className="grid justify-items-start gap-4 *:w-full"
          onSubmit={(event) => {
            event.preventDefault()
            rename.mutate({ name: String(new FormData(event.currentTarget).get("name")) })
          }}
        >
          <ErrorMessage error={rename.error} />
          <Field label="Your name" name="name" className="bg-card" defaultValue={me.name} maxLength={120} required />
          <Button type="submit" variant="outline" className="w-auto!" disabled={rename.isPending}>
            Save changes
          </Button>
        </form>
      </section>
      <section className="grid max-w-sm gap-3" aria-labelledby="your-password">
        <h2 id="your-password">Password</h2>
        <form
          ref={password}
          className="grid justify-items-start gap-4 *:w-full"
          onSubmit={(event) => {
            event.preventDefault()
            const form = new FormData(event.currentTarget)
            change.mutate({ current_password: String(form.get("current")), password: String(form.get("new")) })
          }}
        >
          <ErrorMessage error={change.error} />
          <input type="email" autoComplete="username" value={me.email} readOnly hidden />
          <Field
            label="Current password"
            name="current"
            type="password"
            className="bg-card"
            autoComplete="current-password"
            required
          />
          <Field
            label="New password"
            name="new"
            type="password"
            className="bg-card"
            autoComplete="new-password"
            minLength={10}
            maxLength={128}
            hint="At least 10 characters. Your other devices will be signed out."
            required
          />
          <Button type="submit" variant="outline" className="w-auto!" disabled={change.isPending}>
            Change password
          </Button>
        </form>
      </section>
    </>
  )
}
