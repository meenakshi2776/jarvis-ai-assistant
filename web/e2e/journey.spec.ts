import { expect, test } from "@playwright/test"
import { login, PASSWORD, register, say } from "./helpers"

test("from registration to a finished task", async ({ page, browser }) => {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(String(e)))
  page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("401")) errors.push(m.text()) })
  const email = await register(page)

  // Ask from the home page.
  await page.getByLabel("Ask JARVIS").fill("Add a task to buy rice")
  await page.getByRole("button", { name: "Send" }).click()
  await expect(page.getByText("Add task: buy rice")).toBeVisible()
  await expect(page.getByText("That's done.")).toBeVisible()
  await expect(page).toHaveURL(/chat\/[\w-]+/)

  // A second device sees it without reloading.
  const other = await (await browser.newContext()).newPage()
  await login(other, email)
  await other.getByRole("link", { name: "Tasks", exact: true }).click()
  await expect(other.getByText("buy rice")).toBeVisible()
  await say(page, "Remind me to call mum")
  await expect(other.getByText("call mum")).toBeVisible()
  await expect(other.getByText(/Tomorrow, 9:00/)).toBeVisible()

  // Deleting waits for approval.
  await say(page, "Delete the rice task")
  await expect(page.getByText("Delete task: buy rice")).toBeVisible()
  await expect(other.getByText("buy rice")).toBeVisible()
  await page.getByRole("button", { name: "Approve" }).click()
  await expect(page.getByText("Done").last()).toBeVisible()
  await expect(other.getByText("buy rice")).toHaveCount(0)

  // The conversation survives a reload, and so does the session.
  await page.reload()
  await expect(page.getByText("Delete the rice task")).toBeVisible()
  await expect(page.locator("body")).not.toContainText("undefined")
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  expect(overflow).toBeLessThanOrEqual(0)
  expect(errors).toEqual([])

  // Sign out.
  await page.goto("/settings/account")
  await page.getByRole("button", { name: "Sign out of this device" }).click()
  await expect(page.getByRole("button", { name: "Sign in" }).or(page.getByRole("button", { name: "Create account" }))).toBeVisible()
  await login(page, email, PASSWORD)
})
