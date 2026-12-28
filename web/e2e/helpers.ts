import { expect, type Page } from "@playwright/test"

export const PASSWORD = "correct horse battery"
let count = 0

export async function register(page: Page, name = "Meera") {
  const email = `person${Date.now()}${count++}@example.com`
  await page.goto("/")
  await page.getByLabel("Your name").fill(name)
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Create account" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toContainText(name)
  await expect(page.getByText("JARVIS: Ready")).toBeVisible()
  return email
}
export async function login(page: Page, email: string, password = PASSWORD) {
  await page.goto("/login")
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(password)
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible()
}
export async function say(page: Page, text: string) {
  await page.getByLabel("Message", { exact: true }).fill(text)
  await page.getByRole("button", { name: "Send" }).click()
}
