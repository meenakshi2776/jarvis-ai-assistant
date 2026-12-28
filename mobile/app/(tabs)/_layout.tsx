import { Tabs } from "expo-router"
import { useEffect } from "react"
import type { Reminder, Task } from "@shared/types"
import { registerPush, scheduleOnPhone } from "../../src/reminders"
import { useData, useMe } from "../../src/session"
import { Icon, useTheme } from "../../src/ui"

const TABS = [
  ["index", "Home", "home-outline"], ["chat", "Chat", "chatbubble-outline"], ["tasks", "Tasks", "checkbox-outline"],
  ["files", "Files", "document-text-outline"], ["settings", "Settings", "settings-outline"],
] as const

/** Keeps the phone's own notification schedule equal to the account's reminders and tasks. */
function PhoneSchedule() {
  const { notifications } = useMe()
  const reminders = useData<Reminder[]>("/api/reminders", ["reminders"])
  const tasks = useData<Task[]>("/api/tasks", ["tasks"])
  useEffect(() => { void registerPush() }, [])
  useEffect(() => {
    if (reminders.data && tasks.data) void scheduleOnPhone(reminders.data, tasks.data, notifications)
  }, [reminders.data, tasks.data, notifications])
  return null
}

export default function TabsLayout() {
  const theme = useTheme()
  return (
    <>
      <PhoneSchedule />
      <Tabs screenOptions={{
        headerShown: false, tabBarActiveTintColor: theme.accent, tabBarInactiveTintColor: theme.soft,
        tabBarStyle: { backgroundColor: theme.panel, borderTopColor: theme.line }, tabBarHideOnKeyboard: true,
        sceneStyle: { backgroundColor: theme.ground },
      }}>
        {TABS.map(([name, title, icon]) => (
          <Tabs.Screen key={name} name={name} options={{ title, tabBarIcon: ({ color }) => <Icon name={icon} color={String(color)} /> }} />
        ))}
      </Tabs>
    </>
  )
}
