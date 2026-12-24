import { useMutation, useQuery } from "@tanstack/react-query"
import { useRef } from "react"
import { toast } from "sonner"
import { ConfirmButton } from "@/components/confirm-button"
import { ErrorMessage, Loaded } from "@/components/feedback"
import { Field } from "@/components/field"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { dateTime, expiry } from "@/lib/format"
import { grantable, managesPeople, mayChange, ROLES } from "@/lib/labels"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"
import { useOrganization, useSession } from "@/services/session"

type Role = Schemas["Role"]

export function People() {
  const { id, name, role } = useOrganization()
  const manages = managesPeople(role)
  return (
    <>
      <PageHeader title={name} intro={`Your role here is ${ROLES[role].label.toLowerCase()}.`} />
      <Members />
      {manages && <Invitations key={id} />}
      {manages && <Rename key={`${id} ${name}`} />}
    </>
  )
}

function Members() {
  const { id: organization_id, role: mine } = useOrganization()
  const me = useSession()
  const members = useQuery(queries.members(organization_id))
  const changeRole = useAction(
    ({ user_id, role }: { user_id: string; role: Role }) =>
      call(
        http.PATCH("/api/v1/organizations/{organization_id}/members/{user_id}", {
          params: { path: { organization_id, user_id } },
          body: { role },
        }),
      ),
    "Role changed",
  )
  const remove = useAction(
    (user_id: string) =>
      call(
        http.DELETE("/api/v1/organizations/{organization_id}/members/{user_id}", {
          params: { path: { organization_id, user_id } },
        }),
      ),
    "Removed from the organization",
  )
  const leave = useAction(async () => {
    await call(
      http.DELETE("/api/v1/organizations/{organization_id}/members/{user_id}", {
        params: { path: { organization_id, user_id: me.id } },
      }),
    )
    window.location.assign("/")
  }, "You left the organization")

  return (
    <section className="grid gap-3" aria-labelledby="members">
      <h2 id="members">Members</h2>
      <Loaded query={members}>
        {({ items }) => (
          <ul className="bg-card divide-y rounded-lg border">
            {items.map((member) => {
              const self = member.user_id === me.id
              const editable = mayChange(mine, member.role)
              return (
                <li key={member.user_id} className="flex flex-wrap items-center gap-3 p-3 sm:px-4">
                  <span className="mr-auto grid min-w-0 basis-56">
                    <span className="truncate font-medium">
                      {member.name}
                      {self && " (you)"}
                    </span>
                    <span className="text-muted-foreground truncate">{member.email}</span>
                  </span>
                  {editable ? (
                    <NativeSelect
                      aria-label={`Role of ${member.name}`}
                      value={member.role}
                      disabled={changeRole.isPending}
                      onChange={(event) =>
                        changeRole.mutate({ user_id: member.user_id, role: event.target.value as Role })
                      }
                    >
                      {grantable(mine).map((role) => (
                        <NativeSelectOption key={role} value={role}>
                          {ROLES[role].label}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  ) : (
                    <span>{ROLES[member.role].label}</span>
                  )}
                  {self ? (
                    <ConfirmButton
                      variant="ghost"
                      size="sm"
                      question="Leave this organization?"
                      consequence="You lose access to its projects until someone invites you again."
                      confirm="Leave organization"
                      onConfirm={() => leave.mutate()}
                    >
                      Leave
                    </ConfirmButton>
                  ) : (
                    editable && (
                      <ConfirmButton
                        variant="ghost"
                        size="sm"
                        aria-label={`Remove ${member.name}`}
                        question={`Remove ${member.name}?`}
                        consequence="They lose access to every project here straight away. Their work stays."
                        confirm="Remove person"
                        onConfirm={() => remove.mutate(member.user_id)}
                      >
                        Remove
                      </ConfirmButton>
                    )
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </Loaded>
    </section>
  )
}

function Invitations() {
  const { id: organization_id, role: mine } = useOrganization()
  const { email_verified } = useSession()
  const invitations = useQuery(queries.invitations(organization_id))
  const form = useRef<HTMLFormElement>(null)
  const invite = useMutation({
    mutationFn: (body: Schemas["InvitationIn"]) =>
      call(
        http.POST("/api/v1/organizations/{organization_id}/invitations", { params: { path: { organization_id } }, body }),
      ),
    onSuccess: (sent) => {
      form.current?.reset()
      toast.success(`Invitation sent to ${sent.email}`)
    },
  })
  const revoke = useAction(
    (invitation_id: string) =>
      call(
        http.DELETE("/api/v1/organizations/{organization_id}/invitations/{invitation_id}", {
          params: { path: { organization_id, invitation_id } },
        }),
      ),
    "Invitation withdrawn",
  )

  return (
    <section className="grid gap-3" aria-labelledby="invite">
      <h2 id="invite">Invite someone</h2>
      <form
        ref={form}
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          const data = new FormData(event.currentTarget)
          invite.mutate({ email: String(data.get("email")), role: data.get("role") as Role })
        }}
      >
        <div className="w-full sm:w-72">
          <Field label="Email" name="email" type="email" className="bg-card" required disabled={!email_verified} />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="invite-role">Role</Label>
          <NativeSelect
            id="invite-role"
            name="role"
            className="bg-card"
            defaultValue="designer"
            disabled={!email_verified}
          >
            {grantable(mine).map((role) => (
              <NativeSelectOption key={role} value={role}>
                {ROLES[role].label}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <Button type="submit" disabled={!email_verified || invite.isPending}>
          Send invitation
        </Button>
      </form>
      <ErrorMessage error={invite.error} />
      <details className="text-muted-foreground">
        <summary className="cursor-pointer">What each role can do</summary>
        <dl className="mt-2 grid gap-1">
          {Object.values(ROLES).map(({ label, about }) => (
            <div key={label} className="flex flex-wrap gap-x-3">
              <dt className="text-foreground w-44">{label}</dt>
              <dd>{about}</dd>
            </div>
          ))}
        </dl>
      </details>
      {invitations.data && invitations.data.items.length > 0 && (
        <ul className="bg-card divide-y rounded-lg border" aria-label="Pending invitations">
          {invitations.data.items.map((invitation) => (
            <li key={invitation.id} className="flex flex-wrap items-center gap-3 p-3 sm:px-4">
              <span className="mr-auto grid min-w-0 basis-56">
                <span className="truncate font-medium">{invitation.email}</span>
                <span className="text-muted-foreground" title={dateTime(invitation.expires_at)}>
                  {expiry(invitation.expires_at)}
                </span>
              </span>
              <span>{ROLES[invitation.role].label}</span>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Withdraw the invitation to ${invitation.email}`}
                onClick={() => revoke.mutate(invitation.id)}
              >
                Withdraw
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Rename() {
  const { id: organization_id, name } = useOrganization()
  const rename = useMutation({
    mutationFn: (body: Schemas["OrganizationIn"]) =>
      call(http.PATCH("/api/v1/organizations/{organization_id}", { params: { path: { organization_id } }, body })),
    onSuccess: () => toast.success("Changes saved"),
  })
  return (
    <section className="grid gap-3" aria-labelledby="rename">
      <h2 id="rename">Organization name</h2>
      <ErrorMessage error={rename.error} />
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          rename.mutate({ name: String(new FormData(event.currentTarget).get("name")) })
        }}
      >
        <div className="w-full sm:w-72">
          <Field label="Name" name="name" className="bg-card" defaultValue={name} maxLength={120} required />
        </div>
        <Button type="submit" variant="outline" disabled={rename.isPending}>
          Save changes
        </Button>
      </form>
    </section>
  )
}
