import { blocks } from "../src/markdown"
import { plan } from "../src/reminders"

jest.mock("../src/session", () => ({ api: {} }))
jest.mock("expo-notifications", () => ({ setNotificationHandler: jest.fn() }))

const now = new Date("2030-01-10T12:00:00Z")
const prefs = { reminders: true, tasks: true, updates: true, briefing: false, briefing_time: "08:00" }
const reminder = (text: string, remind_at: string, status = "scheduled") => ({ id: text, text, remind_at, repeat: "none", status }) as never
const task = (title: string, due_at: string | null, status = "todo") => ({ id: title, title, due_at, status }) as never

test("plans future reminders and due tasks, soonest first", () => {
  const out = plan(
    [reminder("later", "2030-01-12T09:00:00Z"), reminder("past", "2030-01-01T09:00:00Z"), reminder("seen", "2030-01-12T09:00:00Z", "delivered")],
    [task("soon", "2030-01-10T14:00:00Z"), task("done", "2030-01-11T14:00:00Z", "done"), task("undated", null)], prefs, now)
  expect(out.map((p) => [p.title, p.at.toISOString()])).toEqual([["Due soon: soon", "2030-01-10T13:30:00.000Z"], ["later", "2030-01-12T09:00:00.000Z"]])
})
test("respects preferences and the system's limit", () => {
  expect(plan([reminder("a", "2030-02-01T00:00:00Z")], [], { ...prefs, reminders: false }, now)).toEqual([])
  expect(plan(Array.from({ length: 100 }, (_, i) => reminder(`r${i}`, "2030-02-01T00:00:00Z")), [], prefs, now)).toHaveLength(60)
})
test("splits an answer into blocks", () => {
  expect(blocks("# Plan\nOne\ntwo\n\n- a\n2. b\n```js\nx\n\ny\n```")).toEqual([
    { kind: "heading", text: "Plan" }, { kind: "text", text: "One\ntwo" }, { kind: "item", text: "a", marker: "•" },
    { kind: "item", text: "b", marker: "2." }, { kind: "code", text: "x\n\ny" },
  ])
})
