import { screen } from "@testing-library/react"
import { expect, test } from "vitest"
import { me, NOTHING, ORG, project, PROJECT, start } from "@/test/app"

const signedOut = { status: 401, body: { detail: "Sign in to continue." } }

test("after signing in you return to the page you asked for", async () => {
  let signedIn = false
  const { user } = start(`/o/${ORG}/projects/${PROJECT}`, {
    "GET /auth/me": () => (signedIn ? { body: me() } : signedOut),
    "POST /auth/login": () => {
      signedIn = true
      return { body: me() }
    },
    [`GET /projects/${PROJECT}`]: { body: project() },
    [`GET /projects/${PROJECT}/files`]: { body: NOTHING },
    [`GET /projects/${PROJECT}/members`]: { body: NOTHING },
    [`GET /organizations/${ORG}/members`]: { body: NOTHING },
  })
  await user.type(await screen.findByLabelText("Email"), "asha@example.com")
  await user.type(screen.getByLabelText("Password"), "correct horse battery")
  await user.click(screen.getByRole("button", { name: "Sign in" }))
  expect(await screen.findByRole("heading", { name: "Riverside campus" })).toBeVisible()
})

test("a wrong password explains itself and keeps the email", async () => {
  const { user } = start("/sign-in", {
    "GET /auth/me": signedOut,
    "POST /auth/login": { status: 401, body: { detail: "That email and password don't match." } },
  })
  await user.type(await screen.findByLabelText("Email"), "asha@example.com")
  await user.type(screen.getByLabelText("Password"), "wrong")
  await user.click(screen.getByRole("button", { name: "Sign in" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("That email and password don't match.")
  expect(screen.getByLabelText("Email")).toHaveValue("asha@example.com")
})

test("an emailed link sends its token only when the button is pressed", async () => {
  const { calls, user } = start("/verify-email#token=abc_123", {
    "GET /auth/me": signedOut,
    "POST /auth/verify-email": { status: 204 },
  })
  const button = await screen.findByRole("button", { name: "Verify email" })
  expect(calls.some((c) => c.key === "POST /auth/verify-email")).toBe(false)
  await user.click(button)
  expect(await screen.findByText("Your email is verified.")).toBeVisible()
  expect(calls.find((c) => c.key === "POST /auth/verify-email")?.body).toEqual({ token: "abc_123" })
})
