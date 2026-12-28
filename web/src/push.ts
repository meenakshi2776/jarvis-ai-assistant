import { api } from "./app"

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window

const bytes = (key: string) =>
  Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))

export async function currentSubscription() {
  if (!pushSupported()) return null
  return (await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()) ?? null
}

/** Called only from a button, so the browser's permission question is always expected. */
export async function enablePush() {
  const { public_key } = await api.get<{ public_key: string | null }>("/api/push/key")
  if (!public_key) throw new Error("Push notifications are not set up on this server. Notifications still appear inside the app.")
  if ((await Notification.requestPermission()) !== "granted") {
    throw new Error("Notifications are blocked. Allow them in your browser's site settings.")
  }
  await navigator.serviceWorker.register("/sw.js")
  const registration = await navigator.serviceWorker.ready
  const sub = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(public_key) })
  await api.post("/api/push", { kind: "web", endpoint: sub.endpoint, keys: sub.toJSON().keys! })
}

export async function disablePush() {
  const sub = await currentSubscription()
  if (!sub) return
  await api.post("/api/push/remove", { endpoint: sub.endpoint })
  await sub.unsubscribe()
}
