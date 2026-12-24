import { readFile } from "node:fs/promises"
import { expect, test, type Page } from "@playwright/test"

const MAILPIT = process.env.MAILPIT_URL ?? "http://localhost:8025"
const PASSWORD = "correct horse battery"
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
)

/** Follows the link of this kind in the newest message Mailpit caught for the address. */
async function openMailedLink(page: Page, email: string, kind: string) {
  let link = ""
  await expect(async () => {
    const query = encodeURIComponent(`to:"${email}"`)
    const { messages } = await (await fetch(`${MAILPIT}/api/v1/search?query=${query}`)).json()
    for (const { ID } of messages) {
      const { Text } = await (await fetch(`${MAILPIT}/api/v1/message/${ID}`)).json()
      link ||= Text.match(new RegExp(`https?://\\S+/${kind}#token=\\S+`))?.[0] ?? ""
    }
    expect(link).not.toBe("")
  }).toPass({ timeout: 10_000 })
  await page.goto(link)
}

async function register(page: Page, name: string) {
  const email = `${name.toLowerCase()}-${crypto.randomUUID()}@example.com`
  await page.goto("/register")
  await page.getByLabel("Your name").fill(name)
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Create account" }).click()
  await expect(page.getByRole("heading", { name: `${name}'s workspace` })).toBeVisible()
  return email
}

test("a project and its file survive signing out, and roles hold", async ({ page, browser }) => {
  const blocked: string[] = []
  page.on("console", (message) => {
    if (message.text().includes("Content Security Policy")) blocked.push(message.text().slice(0, 200))
  })
  const email = await register(page, "Asha")
  await openMailedLink(page, email, "verify-email")
  await page.getByRole("button", { name: "Verify email" }).click()
  await page.getByRole("link", { name: "Go to your dashboard" }).click()

  // Create a project and add a file.
  await page.getByRole("link", { name: "New project" }).click()
  await page.getByRole("radio", { name: /Urban heat study/ }).check()
  await page.getByLabel("Project name").fill("Patna heat survey")
  await page.getByLabel(/Description/).fill("Boring Road and Kankarbagh.")
  await page.getByRole("button", { name: "Create project" }).click()
  await expect(page.getByRole("heading", { name: "Patna heat survey" })).toBeVisible()
  const projectUrl = page.url()
  await page.getByTestId("file-picker").setInputFiles({ name: "site photo.png", mimeType: "image/png", buffer: PNG })
  await expect(page.getByRole("link", { name: "site photo.png" })).toBeVisible()

  // A mislabelled file is refused with a reason.
  await page
    .getByTestId("file-picker")
    .setInputFiles({ name: "fake.png", mimeType: "image/png", buffer: Buffer.from("<svg/>") })
  await expect(page.getByText("This doesn't look like a real .png file.")).toBeVisible()

  // Sign out, and come straight back to the project after signing in.
  await page.getByRole("button", { name: "Account: Asha" }).click()
  await page.getByRole("menuitem", { name: "Sign out" }).click()
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible()
  await page.goto(projectUrl)
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("heading", { name: "Patna heat survey" })).toBeVisible()
  await expect(page.getByText("Boring Road and Kankarbagh.")).toBeVisible()

  const downloading = page.waitForEvent("download")
  await page.getByRole("link", { name: "site photo.png" }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe("site photo.png")
  expect(await readFile(await download.path())).toEqual(PNG)

  // Invite a viewer, who sees nothing until added.
  const guestContext = await browser.newContext()
  const guest = await guestContext.newPage()
  const guestEmail = await register(guest, "Ravi")
  await page.getByRole("link", { name: "Organization" }).click()
  await page.getByLabel("Email").fill(guestEmail)
  await page.getByLabel("Role", { exact: true }).selectOption("viewer")
  await page.getByRole("button", { name: "Send invitation" }).click()
  await expect(page.getByText(`Invitation sent to ${guestEmail}`)).toBeVisible()
  await openMailedLink(guest, guestEmail, "accept-invitation")
  await guest.getByRole("button", { name: "Accept invitation" }).click()
  await expect(guest.getByRole("heading", { name: "Asha's workspace" })).toBeVisible()
  await guest.goto(projectUrl)
  await expect(guest.getByRole("alert")).toContainText("Project not found.")

  // Once added, the viewer can look but not change.
  await page.goto(projectUrl)
  await page.getByLabel("Add someone").selectOption({ label: `Ravi (${guestEmail})` })
  await page.getByRole("button", { name: "Add", exact: true }).click()
  await expect(page.getByRole("button", { name: "Remove Ravi" })).toBeVisible()
  await guest.reload()
  await expect(guest.getByRole("heading", { name: "Patna heat survey" })).toBeVisible()
  await expect(guest.getByRole("link", { name: "site photo.png" })).toBeVisible()
  await expect(guest.getByRole("button", { name: "Edit details" })).toHaveCount(0)
  await expect(guest.getByRole("button", { name: "Upload file" })).toHaveCount(0)
  await guestContext.close()
  expect(blocked).toEqual([])
})

test("a forgotten password can be replaced", async ({ page }) => {
  const email = await register(page, "Mira")
  await page.getByRole("button", { name: "Account: Mira" }).click()
  await page.getByRole("menuitem", { name: "Sign out" }).click()
  await page.getByRole("link", { name: "Forgot your password?" }).click()
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible() // sign-in has an Email box too
  await page.getByLabel("Email").fill(email)
  await page.getByRole("button", { name: "Email me a link" }).click()
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible()
  await openMailedLink(page, email, "reset-password")
  await page.getByLabel("New password").fill("a brand new password")
  await page.getByRole("button", { name: "Change password" }).click()
  await page.getByRole("link", { name: "Sign in" }).click()
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible()
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill("a brand new password")
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("heading", { name: "Mira's workspace" })).toBeVisible()
})
