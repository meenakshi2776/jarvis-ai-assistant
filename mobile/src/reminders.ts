import Constants from "expo-constants"
import * as Device from "expo-device"
import * as Notifications from "expo-notifications"
import { Platform } from "react-native"
import type { Me, Reminder, Task } from "@shared/types"
import { api } from "./session"

const CHANNEL = "reminders"
const MAX_SCHEDULED = 60  // iOS keeps at most 64 pending notifications per app

Notifications.setNotificationHandler({
  handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
})

export interface Planned { title: string; at: Date; repeat: Reminder["repeat"] }

/** What the phone should announce by itself, soonest first. */
export function plan(reminders: Reminder[], tasks: Task[], prefs: Me["notifications"], now = new Date()): Planned[] {
  const out: Planned[] = []
  if (prefs.reminders) {
    for (const r of reminders) if (r.status === "scheduled") out.push({ title: r.text, at: new Date(r.remind_at), repeat: r.repeat })
  }
  if (prefs.tasks) {
    for (const t of tasks) if (t.status !== "done" && t.due_at) out.push({ title: `Due soon: ${t.title}`, at: new Date(+new Date(t.due_at) - 30 * 60000), repeat: "none" })
  }
  return out.filter((p) => p.at > now).sort((a, b) => +a.at - +b.at).slice(0, MAX_SCHEDULED)
}

export async function notificationsAllowed() { return (await Notifications.getPermissionsAsync()).granted }

export async function askForNotifications() {
  if (Platform.OS === "android") {
    await Notifications.setNotificationChannelAsync(CHANNEL, { name: "Reminders", importance: Notifications.AndroidImportance.HIGH })
  }
  return (await Notifications.requestPermissionsAsync()).granted
}

let remotePush = ""  // this phone's push address, when the server knows it

/** Register for push from the server. Works only in builds made with an Expo project ID. */
export async function registerPush() {
  const projectId = Constants.expoConfig?.extra?.eas?.projectId as string | undefined
  if (!projectId || !Device.isDevice || !(await notificationsAllowed())) return
  try {
    const { data } = await Notifications.getExpoPushTokenAsync({ projectId })
    await api.post("/api/push", { kind: "expo", endpoint: data })
    remotePush = data
  } catch { remotePush = "" }
}

let queue: Promise<void> = Promise.resolve()

/**
 * Hand upcoming reminders to the phone's own scheduler, so they arrive on time even offline or while
 * the server sleeps. Skipped when the server pushes to this phone, to avoid announcing twice.
 */
export function scheduleOnPhone(reminders: Reminder[], tasks: Task[], prefs: Me["notifications"]) {
  queue = queue.then(async () => {
    await Notifications.cancelAllScheduledNotificationsAsync()
    if (remotePush || !(await notificationsAllowed())) return
    for (const p of plan(reminders, tasks, prefs)) {
      await Notifications.scheduleNotificationAsync({
        content: { title: p.title, sound: true },
        trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: p.at, channelId: CHANNEL },
      })
    }
  }).catch(() => {})
  return queue
}
/** Before signing out, so that the next person to use this phone gets none of these. */
export async function clearPhone() {
  if (remotePush) await api.post("/api/push/remove", { endpoint: remotePush }).catch(() => {})
  remotePush = ""
  await cancelPhoneSchedule()
}
export const cancelPhoneSchedule = () => Notifications.cancelAllScheduledNotificationsAsync().catch(() => {})
