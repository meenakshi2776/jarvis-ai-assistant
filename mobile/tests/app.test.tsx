import { act, fireEvent, screen, waitFor } from "@testing-library/react-native"
import { renderRouter } from "expo-router/testing-library"
import * as Audio from "expo-audio"
import { Alert } from "react-native"

jest.mock("expo-secure-store", () => {
  const store = new Map<string, string>()
  return { AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 1, getItemAsync: async (k: string) => store.get(k) ?? null, setItemAsync: async (k: string, v: string) => { store.set(k, v) }, deleteItemAsync: async (k: string) => { store.delete(k) } }
})
jest.mock("expo-notifications", () => ({
  setNotificationHandler: jest.fn(), getPermissionsAsync: async () => ({ granted: false }), cancelAllScheduledNotificationsAsync: jest.fn(async () => {}),
}))
jest.mock("expo-speech", () => ({ stop: jest.fn(async () => {}), speak: jest.fn(), maxSpeechInputLength: 4000 }))
jest.mock("expo-audio", () => ({
  RecordingPresets: { HIGH_QUALITY: {} }, setAudioModeAsync: jest.fn(async () => {}),
  requestRecordingPermissionsAsync: jest.fn(async () => ({ granted: false })),
  useAudioRecorder: () => mockRecorder, useAudioRecorderState: () => ({ durationMillis: 0, metering: -40 }),
}))
const mockRecorder = { prepareToRecordAsync: jest.fn(), record: jest.fn(), stop: jest.fn(), getStatus: () => ({ isRecording: true }), uri: null }

class Socket {
  static last: Socket
  readyState = 1
  sent: Record<string, unknown>[] = []
  onopen?: () => void; onmessage?: (e: { data: string }) => void; onclose?: () => void
  constructor(readonly url: string) { Socket.last = this; setTimeout(() => this.onopen?.(), 0) }
  send(data: string) {
    this.sent.push(JSON.parse(data))
    if (this.sent.length === 1) setTimeout(() => void this.push({ type: "ready" }), 0)
  }
  async push(event: unknown) { await act(async () => this.onmessage?.({ data: JSON.stringify(event) })) }
  close() { this.onclose?.() }
}

const me = {
  id: "u", email: "meera@example.com", role: "user", email_verified: true, created_at: "",
  profile: { display_name: "Meera", timezone: "UTC", theme: "dark" },
  assistant: { name: "JARVIS", greeting: "", personality: "", tone: "casual", response_length: "short", language: "en-US", voice: "", speech_rate: 100, speak_replies: false, wake_phrase: "hey jarvis", wake_enabled: false, memory_enabled: true },
  notifications: { reminders: true, tasks: true, updates: true, briefing: false, briefing_time: "08:00" },
}
const requests: string[] = []

beforeEach(() => {
  requests.length = 0
  Object.assign(globalThis, {
    WebSocket: Socket,
    fetch: jest.fn(async (url: string, init: RequestInit) => {
      const path = url.replace("https://api.test", "")
      requests.push(`${init.method} ${path}`)
      const body = path.startsWith("/api/auth/login")
        ? JSON.parse(String(init.body)).password === "right password" ? { access_token: "a", refresh_token: "r", expires_in: 900 } : null
        : path === "/api/me" ? me : path === "/api/me/today" ? { tasks: [], overdue: [], reminders: [], undated: 0 }
        : path === "/api/voice/status" ? { transcription: true } : []
      return { ok: !!body, status: body ? 200 : 401, json: async () => body ?? { detail: "The email or password is incorrect." } } as Response
    }),
  })
})

async function signIn(password: string) {
  await fireEvent.press(await screen.findByText("I already have an account"))
  await fireEvent.changeText(await screen.findByLabelText("Email"), "meera@example.com")
  await fireEvent.changeText(screen.getByLabelText("Password"), password)
  await waitFor(() => expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled())
  await fireEvent.press(screen.getByRole("button", { name: "Sign in" }))
}

test("sign in, move between screens, chat, and a refused microphone", async () => {
  await renderRouter("./app", { initialUrl: "/" })
  await signIn("wrong password")
  expect(await screen.findByText("The email or password is incorrect.")).toBeTruthy()
  await fireEvent.changeText(screen.getByLabelText("Password"), "right password")
  await waitFor(() => expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled())
  await fireEvent.press(screen.getByRole("button", { name: "Sign in" }))
  expect(await screen.findByText(/Meera$/)).toBeTruthy()
  expect(await screen.findByText("JARVIS: Ready")).toBeTruthy()
  expect(Socket.last.url).toBe("wss://api.test/api/ws")
  expect(Socket.last.url).not.toContain("token")

  // A refused microphone is explained and leads to the phone's settings.
  const alert = jest.spyOn(Alert, "alert").mockImplementation(() => {})
  await fireEvent(screen.getByRole("button", { name: "Talk" }), "pressIn")
  await waitFor(() => expect(alert).toHaveBeenCalledWith("Microphone access is off", expect.any(String), expect.any(Array)))
  expect(Audio.requestRecordingPermissionsAsync).toHaveBeenCalled()
  expect(mockRecorder.record).not.toHaveBeenCalled()

  // Ask from home; the answer streams into the chat screen.
  await fireEvent.changeText(screen.getByLabelText("Ask JARVIS"), "hello")
  await fireEvent(screen.getByLabelText("Ask JARVIS"), "submitEditing")
  await waitFor(() => expect(Socket.last.sent.at(-1)).toEqual({ type: "chat", text: "hello", conversation_id: null, attachments: [] }))
  const message = { conversation_id: "c", status: "complete", created_at: "", attachments: [], tools: [] }
  await Socket.last.push({ type: "chat.started", conversation_id: "c", message: { ...message, id: "1", role: "user", content: "hello" } })
  await Socket.last.push({ type: "chat.delta", text: "Hi **Mee" })
  expect(await screen.findByText(/Hi \*\*Mee/)).toBeTruthy()
  await Socket.last.push({ type: "chat.done", conversation_id: "c", message: { ...message, id: "2", role: "assistant", content: "Hi there" } })
  expect(await screen.findByText("Hi there")).toBeTruthy()

  // Another device changes something.
  requests.length = 0
  await Socket.last.push({ type: "changed", entities: ["tasks"] })
  await waitFor(() => expect(requests).toContain("GET /api/tasks"))
}, 30000)
