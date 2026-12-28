import type { Api } from "./api"
import type { LiveEvent } from "./types"

export type LiveState = "connecting" | "online" | "offline"

/** One WebSocket that reconnects by itself. Carries chat and "something changed" events. */
export class Live {
  state: LiveState = "connecting"
  private socket: WebSocket | null = null
  private listeners = new Set<(event: LiveEvent) => void>()
  private watchers = new Set<(state: LiveState) => void>()
  private attempts = 0
  private stopped = false
  private retry: ReturnType<typeof setTimeout> | undefined
  private heartbeat: ReturnType<typeof setInterval> | undefined
  private lastSeen = 0

  constructor(private api: Api) {}

  on(listener: (event: LiveEvent) => void) {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  watch(watcher: (state: LiveState) => void) {
    this.watchers.add(watcher)
    return () => { this.watchers.delete(watcher) }
  }

  private set(state: LiveState) {
    if (state === this.state) return
    this.state = state
    this.watchers.forEach((w) => w(state))
  }

  async start() {
    this.stopped = false
    clearTimeout(this.retry)
    let token: string | null = null
    try { token = await this.api.accessToken() } catch { return this.again() }
    if (!token || this.stopped) return
    const base = this.api.options.baseUrl || location.origin
    const socket = new WebSocket(base.replace(/^http/, "ws") + "/api/ws")
    this.socket = socket
    socket.onopen = () => socket.send(JSON.stringify({ type: "auth", token, client: this.api.options.client }))
    socket.onmessage = (message) => {
      this.lastSeen = Date.now()
      const event = JSON.parse(String(message.data)) as LiveEvent
      if (event.type === "ready") {
        this.attempts = 0
        this.set("online")
        clearInterval(this.heartbeat)
        this.heartbeat = setInterval(() => {
          // A phone that slept can hold a socket that is dead but never reported closed.
          if (Date.now() - this.lastSeen > 65000) socket.close()
          else this.send({ type: "ping" })
        }, 25000)
      }
      this.listeners.forEach((l) => l(event))
    }
    socket.onclose = () => {
      if (this.socket !== socket) return
      clearInterval(this.heartbeat)
      this.socket = null
      this.set("offline")
      this.again()
    }
  }

  private again() {
    if (this.stopped) return
    this.set("offline")
    clearTimeout(this.retry)
    const delay = Math.min(30000, 1000 * 2 ** this.attempts++) * (0.7 + Math.random() * 0.6)
    this.retry = setTimeout(() => void this.start(), delay)
  }

  /** Reconnect now, for example when the app returns to the foreground. */
  wake() {
    if (this.socket || this.stopped) return
    this.attempts = 0
    void this.start()
  }

  stop() {
    this.stopped = true
    clearTimeout(this.retry)
    clearInterval(this.heartbeat)
    const socket = this.socket
    this.socket = null
    socket?.close()
  }

  send(payload: Record<string, unknown>): boolean {
    if (this.socket?.readyState !== 1) return false
    this.socket.send(JSON.stringify(payload))
    return true
  }
}
