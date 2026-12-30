import { expect, test, type Page } from "@playwright/test"
import { login, PASSWORD, register, say } from "./helpers"

test("wrong password and closed pages", async ({ page }) => {
  await page.goto("/tasks")
  await expect(page).toHaveURL(/login/)
  await page.getByLabel("Email").fill("nobody@example.com")
  await page.getByLabel("Password").fill("wrong password")
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("alert")).toHaveText("The email or password is incorrect.")
})

test("tasks and reminders by hand", async ({ page }) => {
  await register(page)
  await page.getByRole("link", { name: "Tasks", exact: true }).click()
  await page.getByRole("button", { name: "Add task" }).click()
  await page.getByLabel("Task", { exact: true }).fill("Pay rent")
  await page.getByLabel("Priority").selectOption("high")
  await page.getByRole("dialog").getByRole("button", { name: "Add task" }).click()
  await expect(page.getByText("High priority, Personal")).toBeVisible()
  await page.getByRole("button", { name: /Pay rent High/ }).click()
  await page.getByLabel("Task", { exact: true }).fill("Pay the rent")
  await page.getByRole("button", { name: "Save changes" }).click()
  await page.getByLabel("Done: Pay the rent").click()
  await expect(page.getByText("No open tasks.")).toBeVisible()
  await page.getByRole("button", { name: "Add reminder" }).click()
  await page.getByLabel("Remind me to").fill("Stand up")
  await page.getByRole("button", { name: "Set reminder" }).click()
  await page.getByRole("button", { name: "Delete Stand up" }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click()
  await expect(page.getByText("No reminders are set.")).toBeVisible()
})

test("a file is uploaded, asked about and deleted", async ({ page }) => {
  await register(page)
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Files" }).click()
  await page.getByLabel("Add files").setInputFiles({ name: "lease.txt", mimeType: "text/plain", buffer: Buffer.from("The deposit is 40000 rupees.") })
  await expect(page.getByText("lease.txt", { exact: true })).toBeVisible()
  await page.getByLabel("Add files").setInputFiles({ name: "bad.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 nope") })
  await expect(page.getByText("This PDF is damaged")).toBeVisible()
  await page.getByRole("link", { name: "Chat" }).click()
  await say(page, "What do my files say about deposit")
  await expect(page.getByText(/page 1: The deposit is 40000/)).toBeVisible()
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Files" }).click()
  const download = page.waitForEvent("download")
  await page.getByRole("button", { name: "Download lease.txt" }).click()
  expect((await download).suggestedFilename()).toBe("lease.txt")
  await page.getByRole("button", { name: "Delete lease.txt" }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click()
  await expect(page.getByText("No files yet.")).toBeVisible()
})

test("stopping an answer, then renaming, searching and deleting", async ({ page }) => {
  await register(page)
  await page.getByRole("link", { name: "Chat" }).click()
  await say(page, "Tell me a long story")
  await expect(page.getByText(/word word/)).toBeVisible()
  await page.getByRole("button", { name: "Stop answering" }).click()
  await expect(page.getByText("Stopped before the end.")).toBeVisible()
  await say(page, "my name")
  await expect(page.getByText("Your name is Meera.")).toBeVisible()
  await page.getByRole("button", { name: "Copy answer" }).last().click()
  await expect(page.getByText("Copied")).toBeVisible()
  await page.getByRole("button", { name: /^Rename/ }).click()
  await page.getByRole("dialog").getByLabel("Name").fill("Story time")
  await page.getByRole("dialog").getByRole("button", { name: "Rename" }).click()
  await page.getByLabel("Search conversations").fill("your name is")
  await expect(page.getByRole("link", { name: /Story time.*Your name is Meera/ })).toBeVisible()
  await page.getByRole("button", { name: "Delete Story time" }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click()
  await expect(page.getByText("Nothing matches that search.")).toBeVisible()
  await expect(page.getByRole("heading", { name: "What can I do for you?" })).toBeVisible()
})

test("settings change the assistant and sync", async ({ page }) => {
  await register(page)
  await page.goto("/settings/assistant")
  await page.getByLabel("Name").fill("Friday")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByRole("complementary").getByText("Friday")).toBeVisible()
  await page.getByRole("link", { name: "Memory" }).click()
  await page.getByLabel("New memory").fill("Allergic to peanuts")
  await page.getByRole("button", { name: "Add" }).click()
  await page.getByRole("button", { name: "Edit: Allergic to peanuts" }).click()
  await page.getByLabel("Memory", { exact: true }).fill("Allergic to cashews")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Allergic to cashews")).toBeVisible()
  await page.getByRole("button", { name: "Delete: Allergic to cashews" }).click()
  await expect(page.getByText("Nothing is remembered yet.")).toBeVisible()
  await page.getByRole("link", { name: "Account" }).click()
  await page.getByLabel("Light theme").click()
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light")
  await page.getByRole("link", { name: "Connections" }).click()
  await expect(page.getByText("Not set up on this server.").first()).toBeVisible()
})

test("deleting the account", async ({ page }) => {
  const email = await register(page)
  await page.goto("/settings/account")
  await page.getByRole("button", { name: "Delete account" }).click()
  await page.getByRole("dialog").getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Delete account and data" }).click()
  await page.waitForURL(/login|\/$/)
  await page.goto("/login")
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("alert")).toBeVisible()
})

test("administrator sees usage and can disable an account", async ({ page, browser }) => {
  const user = await (await browser.newContext()).newPage()
  const email = await register(user, "Ravi")
  await login(page, "owner@example.com", "owner password 123")
  await page.getByRole("link", { name: "Admin" }).click()
  await expect(page.getByRole("heading", { name: "Messages per day" })).toBeVisible()
  await page.getByRole("link", { name: "Accounts" }).click()
  await page.getByLabel("Search by email").fill(email)
  await page.getByRole("listitem").filter({ hasText: email }).getByRole("button", { name: "Disable" }).click()
  await expect(page.getByText("Disabled", { exact: true })).toBeVisible()
  await user.reload()
  await expect(user.getByRole("button", { name: "Sign in" }).or(user.getByRole("button", { name: "Create account" }))).toBeVisible()
  await page.getByRole("link", { name: "Service" }).click()
  await expect(page.getByText("Allow new registrations")).toBeVisible()
  await page.getByRole("link", { name: "Logs" }).click()
  await expect(page.getByText("admin: user changed").first()).toBeVisible()
})

test("voice with the browser's recogniser, answered aloud", async ({ page }) => {
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, unknown>
    w.spoken = []
    class Fake {
      onresult?: (e: unknown) => void; onend?: () => void
      start() { setTimeout(() => { this.onresult?.({ results: [[{ transcript: "my name" }]] }) }, 100); setTimeout(() => this.onend?.(), 300) }
      stop() { this.onend?.() }
      abort() { this.onend?.() }
    }
    w.SpeechRecognition = Fake
    w.webkitSpeechRecognition = Fake
    speechSynthesis.speak = (u) => { (w.spoken as string[]).push(u.text) }
  })
  await register(page)
  await page.getByRole("button", { name: "Talk" }).click()
  await expect(page.getByText("Your name is Meera.")).toBeVisible()
  await expect.poll(() => page.evaluate(() => (window as unknown as { spoken: string[] }).spoken.join(""))).toBe("Your name is Meera.")
  await page.getByRole("button", { name: "Stop speaking" }).click()
  await expect(page.getByRole("button", { name: "Talk" })).toBeVisible()
})

test("voice by recording, where the browser has no recogniser", async ({ page }) => {
  await page.addInitScript(() => { Object.assign(window, { SpeechRecognition: undefined, webkitSpeechRecognition: undefined }) })
  let bytes = 0
  await page.route("**/api/voice/transcribe", (route) => {
    bytes = route.request().postDataBuffer()?.length ?? 0
    return route.fulfill({ json: { text: "my name" } })
  })
  await register(page)
  await page.getByRole("button", { name: "Talk" }).click()
  await expect(page.getByRole("button", { name: "Finish" })).toBeVisible()
  await page.waitForTimeout(900)
  await page.getByRole("button", { name: "Finish" }).click()
  await expect(page.getByText("Your name is Meera.")).toBeVisible()
  expect(bytes).toBeGreaterThan(1000)
})

test("blocked microphone is explained", async ({ page }) => {
  await page.addInitScript(() => {
    Object.assign(window, { SpeechRecognition: undefined, webkitSpeechRecognition: undefined })
    navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("no", "NotAllowedError"))
  })
  await register(page)
  await page.getByRole("button", { name: "Talk" }).click()
  await expect(page.getByText(/Microphone access is blocked/)).toBeVisible()
})

test("losing and regaining the connection", async ({ page, context }) => {
  await register(page)
  await page.getByRole("link", { name: "Tasks", exact: true }).click()
  await context.setOffline(true)
  await page.getByRole("button", { name: "Add task" }).click()
  await page.getByLabel("Task", { exact: true }).fill("Offline task")
  await page.getByRole("dialog").getByRole("button", { name: "Add task" }).click()
  await expect(page.getByRole("status").getByText("You appear to be offline.")).toBeVisible()
  await expect(page.getByLabel("Task", { exact: true })).toHaveValue("Offline task")  // nothing typed is lost
  await context.setOffline(false)
  await page.getByRole("dialog").getByRole("button", { name: "Add task" }).click()
  await expect(page.getByRole("button", { name: /Offline task/ }).first()).toBeVisible()
})

test("the administrator's timezone comes from the browser, once", async ({ browser }) => {
  const page = await (await browser.newContext({ timezoneId: "Asia/Calcutta" })).newPage()
  await login(page, "owner@example.com", "owner password 123")
  await page.goto("/settings/account")
  await expect(page.getByLabel("Timezone")).toHaveValue(/Asia\/(Calcutta|Kolkata)/)
  await page.getByLabel("Timezone").selectOption("UTC")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByText("Saved")).toBeVisible()
  await page.reload()
  await expect(page.getByLabel("Timezone")).toHaveValue("UTC")
})

const photo = async (page: Page, width = 3000, height = 2000) => Buffer.from(await page.evaluate(([w, h]) => {
  const c = document.createElement("canvas"); c.width = w; c.height = h
  const x = c.getContext("2d")!; x.fillStyle = "#2a7"; x.fillRect(0, 0, w, h); x.fillStyle = "#fc3"; x.fillRect(w / 4, h / 4, w / 2, h / 2)
  return c.toDataURL("image/png").split(",")[1]
}, [width, height] as const), "base64")

test("photos and documents in one message", async ({ page }) => {
  await register(page)
  await page.getByRole("link", { name: "Chat" }).click()
  const upload = page.waitForRequest((r) => r.url().endsWith("/api/documents") && r.method() === "POST")
  await page.getByTestId("attach").setInputFiles({ name: "garden.png", mimeType: "image/png", buffer: await photo(page) })
  expect(Number((await (await upload).allHeaders())["content-length"])).toBeLessThan(200_000)
  await page.getByTestId("attach").setInputFiles({ name: "wrong.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") })
  await expect(page.getByText(/Use a photo, PDF, Word/)).toBeVisible()
  await expect(page.getByRole("list", { name: "Attached" }).getByRole("listitem")).toHaveCount(1)
  // Without any words.
  await page.getByRole("button", { name: "Send" }).click()
  await expect(page.getByText("I can see 1 photo.")).toBeVisible()
  const picture = page.getByRole("img", { name: "garden.jpg" })
  await expect(picture).toBeVisible()
  expect(await picture.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(1600)
  await expect(page.getByRole("list", { name: "Attached" })).toHaveCount(0)
  await page.reload()
  await expect(picture).toBeVisible()

  await page.getByRole("link", { name: "New conversation" }).click()
  await page.getByTestId("attach").setInputFiles({ name: "wifi.txt", mimeType: "text/plain", buffer: Buffer.from("The wifi name is Lotus.") })
  await say(page, "what is this")
  await expect(page.getByText("The file begins: The wifi name is Lotus.")).toBeVisible()
  await expect(page.getByRole("button", { name: "wifi.txt" })).toBeVisible()
})

test("a photo from the home page, and removing one", async ({ page }) => {
  await register(page)
  const file = { name: "a.png", mimeType: "image/png", buffer: await photo(page, 60, 40) }
  await page.getByTestId("attach").setInputFiles([file, { ...file, name: "b.png" }])
  await page.getByRole("button", { name: "Remove a.png" }).click()
  await page.getByLabel("Ask JARVIS").fill("What is it?")
  await page.getByRole("button", { name: "Send" }).click()
  await expect(page.getByText("I can see 1 photo.")).toBeVisible()
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Files" }).click()
  await expect(page.getByText("b.jpg", { exact: true })).toBeVisible()
  await expect(page.getByText("a.jpg", { exact: true })).toHaveCount(0)
})
