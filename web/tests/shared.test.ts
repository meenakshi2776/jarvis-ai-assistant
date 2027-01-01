import { afterEach, describe, expect, it, vi } from "vitest"
import { Api, ApiError } from "@shared/api"
import { chatReducer, emptyChat, progressText, speakable, type ChatAction } from "@shared/chat"
import { dayFraction, greeting, toLocalInput, when } from "@shared/time"
import type { Message, ToolExecution } from "@shared/types"

const message = (over: Partial<Message> = {}): Message => ({ id: "m", conversation_id: "c", role: "assistant", content: "hi", status: "complete", created_at: "", attachments: [], tools: [], ...over })
const tool = (status: ToolExecution["status"]): ToolExecution => ({ id: "t", conversation_id: "c", message_id: null, tool: "x", label: "X", arguments: {}, status, result: "", created_at: "" })
const play = (...actions: ChatAction[]) => actions.reduce(chatReducer, emptyChat)

describe("chat", () => {
  it("streams an answer and keeps it", () => {
    const s = play({ type: "send", text: "q" }, { type: "chat.started", conversation_id: "c", message: message({ id: "u", role: "user", content: "q" }) },
      { type: "chat.tool", tool: tool("running") }, { type: "chat.tool", tool: tool("succeeded") }, { type: "chat.delta", text: "a" }, { type: "chat.delta", text: "b" })
    expect(s.draft).toMatchObject({ text: "ab", thinking: false })
    expect(s.draft!.tools).toHaveLength(1)
    const done = chatReducer(s, { type: "chat.done", conversation_id: "c", message: message({ content: "ab" }) })
    expect(done.draft).toBeNull()
    expect(done.messages.map((m) => m.id)).toEqual(["u", "m"])
  })
  it("keeps a partial answer when stopped or failed", () => {
    const s = play({ type: "send", text: "q" }, { type: "chat.delta", text: "par" }, { type: "chat.error", detail: "Broken" })
    expect(s.error).toBe("Broken")
    expect(s.messages.at(-1)).toMatchObject({ content: "par", status: "interrupted" })
  })
  it("says when it is waiting for the provider", () => {
    const s = play({ type: "send", text: "q" }, { type: "chat.waiting", seconds: 12 })
    expect(progressText(s.draft!)).toContain("12 seconds")
    expect(progressText(chatReducer(s, { type: "chat.delta", text: "a" }).draft!)).toBe("Thinking")
  })
  it("ignores answers to questions asked elsewhere", () => {
    expect(play({ type: "chat.delta", text: "x" })).toEqual(emptyChat)
  })
  it("reads only words aloud", () => {
    expect(speakable("# Hi\n- **bold** [site](https://x.y) https://z.y\n```\ncode\n```")).toBe("Hi bold site (code is shown on screen)")
  })
})

describe("time", () => {
  const now = new Date(2030, 0, 10, 12)
  it("names nearby days", () => {
    expect(when(new Date(2030, 0, 10, 17, 30).toISOString(), now)).toMatch(/^Today, 5:30/)
    expect(when(new Date(2030, 0, 11, 9).toISOString(), now)).toMatch(/^Tomorrow/)
    expect(when(new Date(2031, 0, 11, 9).toISOString(), now)).toContain("2031")
  })
  it("round trips the local input value", () => {
    expect(new Date(toLocalInput(now)).getTime()).toBe(now.getTime())
  })
  it("places noon halfway and greets by hour", () => {
    expect(dayFraction(now)).toBe(0.5)
    expect(greeting(now)).toBe("Good afternoon")
  })
})

describe("api client", () => {
  afterEach(() => vi.unstubAllGlobals())
  const make = (answers: [number, unknown][]) => {
    let stored: string | null = "r0"
    const out = vi.fn()
    const calls: string[] = []
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      calls.push(url)
      const [status, body] = answers.shift()!
      return new Response(status === 204 ? null : JSON.stringify(body), { status })
    }))
    const api = new Api({ baseUrl: "", client: "mobile", onSignedOut: out, store: { read: async () => stored, write: async (t) => { stored = t } } })
    return { api, calls, out, stored: () => stored }
  }
  const tokens = { access_token: "a", expires_in: 900, refresh_token: "r1" }

  it("refreshes once for simultaneous requests", async () => {
    const t = make([[200, tokens], [200, 1], [200, 2]])
    await Promise.all([t.api.get("/x"), t.api.get("/y")])
    expect(t.calls.filter((c) => c.includes("refresh"))).toHaveLength(1)
    expect(t.stored()).toBe("r1")
  })
  it("signs out when the session is gone", async () => {
    const t = make([[401, {}]])
    await expect(t.api.get("/x")).rejects.toThrow("session has ended")
    expect(t.out).toHaveBeenCalled()
    expect(t.stored()).toBeNull()
  })
  it("keeps the session when the server is only unreachable", async () => {
    const t = make([])
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("network") }))
    await expect(t.api.get("/x")).rejects.toMatchObject({ status: 0 })
    expect(t.out).not.toHaveBeenCalled()
    expect(t.stored()).toBe("r0")
  })
  it("shows the server's explanation", async () => {
    const t = make([[200, tokens], [422, { detail: "Choose a time in the future." }]])
    await expect(t.api.get("/x")).rejects.toEqual(new ApiError("Choose a time in the future.", 422))
  })
})
