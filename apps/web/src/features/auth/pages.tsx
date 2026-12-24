import { useMutation, useQueryClient } from "@tanstack/react-query"
import type { ComponentProps, SubmitEvent } from "react"
import { Link, useLocation, useNavigate } from "react-router"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { AccountLayout } from "@/layouts/account-layout"
import { call, http, type Schemas } from "@/services/api"
import { useSession } from "@/services/session"

const PASSWORD = { type: "password", minLength: 10, maxLength: 128, required: true, autoComplete: "new-password" }

function values(event: SubmitEvent<HTMLFormElement>) {
  event.preventDefault()
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>
}

function TextLink(props: ComponentProps<typeof Link>) {
  return <Link className="text-primary font-medium underline underline-offset-4" {...props} />
}

/** Emailed links carry their token after the #, which browsers don't send to servers. */
const useLinkToken = () => new URLSearchParams(useLocation().hash.slice(1)).get("token") ?? ""

function useSignedIn() {
  const client = useQueryClient()
  return (me: Schemas["MeOut"]) => {
    client.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" }) // left by a previous account
    client.setQueryData(["me"], me)
  }
}

export function SignIn() {
  const { state } = useLocation()
  const signIn = useMutation({
    mutationFn: (body: Schemas["LoginIn"]) => call(http.POST("/api/v1/auth/login", { body })),
    onSuccess: useSignedIn(),
  })
  return (
    <AccountLayout
      title="Sign in"
      intro={
        <>
          New to UrbanClime?{" "}
          <TextLink to="/register" state={state}>
            Create an account
          </TextLink>
        </>
      }
    >
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          const { email = "", password = "" } = values(event)
          signIn.mutate({ email, password })
        }}
      >
        <ErrorMessage error={signIn.error} />
        <Field label="Email" name="email" type="email" autoComplete="email" required />
        <Field label="Password" name="password" type="password" autoComplete="current-password" required />
        <Button type="submit" size="lg" disabled={signIn.isPending}>
          Sign in
        </Button>
        <TextLink to="/forgot-password">Forgot your password?</TextLink>
      </form>
    </AccountLayout>
  )
}

export function Register() {
  const { state } = useLocation()
  const register = useMutation({
    mutationFn: (body: Schemas["RegisterIn"]) => call(http.POST("/api/v1/auth/register", { body })),
    onSuccess: useSignedIn(),
  })
  return (
    <AccountLayout
      title="Create your account"
      intro={
        <>
          Already have one?{" "}
          <TextLink to="/sign-in" state={state}>
            Sign in
          </TextLink>
        </>
      }
    >
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          const { name = "", email = "", password = "" } = values(event)
          register.mutate({ name, email, password })
        }}
      >
        <ErrorMessage error={register.error} />
        <Field label="Your name" name="name" autoComplete="name" maxLength={120} required />
        <Field label="Email" name="email" type="email" autoComplete="email" required />
        <Field label="Password" name="password" hint="At least 10 characters." {...PASSWORD} />
        <Button type="submit" size="lg" disabled={register.isPending}>
          Create account
        </Button>
      </form>
    </AccountLayout>
  )
}

export function ForgotPassword() {
  const ask = useMutation({
    mutationFn: (body: Schemas["EmailIn"]) => call(http.POST("/api/v1/auth/forgot-password", { body })),
  })
  if (ask.isSuccess) {
    return (
      <AccountLayout
        title="Check your email"
        intro={`If ${ask.variables.email} has an account, a link to choose a new password is on its way. It works for one hour.`}
      >
        <TextLink to="/sign-in">Back to sign in</TextLink>
      </AccountLayout>
    )
  }
  return (
    <AccountLayout title="Reset your password" intro="We'll email you a link to choose a new one.">
      <form className="grid gap-4" onSubmit={(event) => ask.mutate({ email: values(event).email ?? "" })}>
        <ErrorMessage error={ask.error} />
        <Field label="Email" name="email" type="email" autoComplete="email" required />
        <Button type="submit" size="lg" disabled={ask.isPending}>
          Email me a link
        </Button>
        <TextLink to="/sign-in">Back to sign in</TextLink>
      </form>
    </AccountLayout>
  )
}

export function ResetPassword() {
  const token = useLinkToken()
  const reset = useMutation({
    mutationFn: (password: string) => call(http.POST("/api/v1/auth/reset-password", { body: { token, password } })),
  })
  if (reset.isSuccess) {
    return (
      <AccountLayout title="Password changed" intro="You've been signed out everywhere. Sign in with your new password.">
        <TextLink to="/sign-in">Sign in</TextLink>
      </AccountLayout>
    )
  }
  return (
    <AccountLayout title="Choose a new password">
      <form className="grid gap-4" onSubmit={(event) => reset.mutate(values(event).password ?? "")}>
        <ErrorMessage error={reset.error} />
        <Field label="New password" name="password" hint="At least 10 characters." {...PASSWORD} />
        <Button type="submit" size="lg" disabled={reset.isPending}>
          Change password
        </Button>
        {reset.isError && <TextLink to="/forgot-password">Ask for a new link</TextLink>}
      </form>
    </AccountLayout>
  )
}

/** Waits for a click, because some mail scanners open links and would use the token up. */
export function VerifyEmail() {
  const token = useLinkToken()
  const { email } = useSession()
  const verify = useMutation({
    mutationFn: () => call(http.POST("/api/v1/auth/verify-email", { body: { token } })),
  })
  if (verify.isSuccess) {
    return (
      <AccountLayout title="Thank you" intro="Your email is verified.">
        <TextLink to="/">Go to your dashboard</TextLink>
      </AccountLayout>
    )
  }
  return (
    <AccountLayout title="Verify your email" intro={`This confirms that ${email} belongs to you.`}>
      <ErrorMessage error={verify.error} />
      <Button size="lg" disabled={verify.isPending} onClick={() => verify.mutate()}>
        Verify email
      </Button>
      {verify.isError && <TextLink to="/">Go to your dashboard to get a new link</TextLink>}
    </AccountLayout>
  )
}

export function AcceptInvitation() {
  const token = useLinkToken()
  const navigate = useNavigate()
  const client = useQueryClient()
  const accept = useMutation({
    mutationFn: () => call(http.POST("/api/v1/invitations/accept", { body: { token } })),
    onSuccess: async (organization) => {
      await client.invalidateQueries({ queryKey: ["me"] }) // the organization has to be known before it opens
      await navigate(`/o/${organization.id}`, { replace: true })
    },
  })
  return (
    <AccountLayout title="Join the organization" intro="You'll be able to work on the projects people share with you.">
      <ErrorMessage error={accept.error} />
      <Button size="lg" disabled={accept.isPending} onClick={() => accept.mutate()}>
        Accept invitation
      </Button>
      <TextLink to="/">Not now</TextLink>
    </AccountLayout>
  )
}
