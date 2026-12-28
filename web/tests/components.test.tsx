import { cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, it, vi } from "vitest"
import type { ToolExecution } from "@shared/types"
import { api } from "../src/app"
import { Text, ToolCard } from "../src/ui/message"

afterEach(() => { cleanup(); vi.restoreAllMocks() })

const email: ToolExecution = {
  id: "t1", conversation_id: null, message_id: null, tool: "send_email", label: "Send email to a@b.co: Hi", result: "", created_at: "",
  arguments: { to: "a@b.co", subject: "Hi", body: "The whole message" }, status: "needs_confirmation",
}

it("shows exactly what will be sent before approval", async () => {
  const post = vi.spyOn(api, "post").mockResolvedValue({ ...email, status: "succeeded" })
  const changed = vi.fn()
  render(<ToolCard tool={email} onChange={changed} />)
  expect(screen.getByText("The whole message")).toBeTruthy()
  await userEvent.click(screen.getByRole("button", { name: "Approve" }))
  expect(post).toHaveBeenCalledWith("/api/activity/t1/decision", { approve: true })
  expect(changed.mock.calls[0][0].status).toBe("succeeded")
})
it("shows why a tool failed", () => {
  render(<ToolCard tool={{ ...email, status: "failed", result: "Google refused the request." }} />)
  expect(screen.getByText("Google refused the request.")).toBeTruthy()
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull()
})
it("renders no images or scripts from an answer", () => {
  const { container } = render(<Text>{"![x](https://evil.example/leak) <script>alert(1)</script> [bad](javascript:alert(1)) **ok**"}</Text>)
  expect(container.querySelector("img, script")).toBeNull()
  expect(container.querySelector("a")?.getAttribute("href") ?? "").not.toContain("javascript")
  expect(container.querySelector("strong")?.textContent).toBe("ok")
})
