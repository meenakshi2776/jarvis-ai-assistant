import { useRouter } from "expo-router"
import { useEffect, useState } from "react"
import { Alert, Pressable, useWindowDimensions, View } from "react-native"
import { clock, greeting, when } from "@shared/time"
import type { Conversation, Notification, Today } from "@shared/types"
import { Dial, type DayMark } from "../../src/dial"
import { api, useData, useLiveState, useMe } from "../../src/session"
import { Field, IconButton, Load, Row, s, Screen, T } from "../../src/ui"
import { useVoice } from "../../src/voice"

export default function Home() {
  const me = useMe()
  const router = useRouter()
  const connection = useLiveState()
  const { width } = useWindowDimensions()
  const [now, setNow] = useState(new Date())
  const [text, setText] = useState("")
  const today = useData<Today>("/api/me/today", ["tasks", "reminders", "settings"])
  const recent = useData<Conversation[]>("/api/conversations?limit=3", ["conversations"])
  const alerts = useData<Notification[]>("/api/notifications", ["notifications"])
  const ask = (question: string, spoken = false) =>
    router.navigate({ pathname: "/chat", params: { ask: question, spoken: spoken ? "1" : "", nonce: String(Date.now()) } })
  const voice = useVoice(me.assistant, (heard) => ask(heard, true))
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 30000); return () => clearInterval(t) }, [])

  const day = today.data
  const marks: DayMark[] = day ? [
    ...day.tasks.filter((t) => t.due_at).map((t) => ({ at: new Date(t.due_at!), label: t.title, kind: "task" as const })),
    ...day.reminders.map((r) => ({ at: new Date(r.remind_at), label: r.text, kind: "reminder" as const })),
  ].sort((a, b) => +a.at - +b.at) : []
  const items = day ? [
    ...day.overdue.map((t) => ({ key: t.id, time: "Overdue", label: t.title, late: true })),
    ...marks.map((m, i) => ({ key: `m${i}`, time: clock(m.at), label: m.label, late: false })),
    ...day.tasks.filter((t) => !t.due_at).map((t) => ({ key: t.id, time: "Started", label: t.title, late: false })),
  ] : null
  const unread = alerts.data?.filter((n) => !n.read) ?? []

  return (
    <Screen title={me.assistant.greeting || `${greeting(now)}, ${me.profile.display_name}`}
      action={<IconButton name={unread.length ? "notifications" : "notifications-outline"} tone={unread.length ? "accent" : "soft"} label={`Notifications, ${unread.length} unread`} onPress={() => {
        const shown = (unread.length ? unread : alerts.data ?? []).slice(0, 6)
        Alert.alert("Notifications", shown.map((n) => [n.title, n.body, when(n.created_at)].filter(Boolean).join("\n")).join("\n\n") || "Nothing yet.")
        if (unread.length) void api.post("/api/notifications/read").catch(() => {})
      }} />}>
      <T tone="soft">{me.assistant.name}: {voice.state === "listening" ? "Listening" : { online: "Ready", connecting: "Connecting", offline: "Offline, reconnecting" }[connection]}</T>
      <Dial voice={voice} marks={marks} now={now} size={Math.min(width - 48, 320)} />
      <View style={{ flexDirection: "row", alignItems: "flex-end" }}>
        <View style={s.grow}><Field label={`Ask ${me.assistant.name}`} placeholder="Plan my day" value={text} onChangeText={setText} returnKeyType="send" maxLength={8000}
          onSubmitEditing={() => { if (text.trim()) { ask(text.trim()); setText("") } }} /></View>
      </View>
      <View>
        <T size={20} weight="strong" accessibilityRole="header">Today</T>
        <Load data={items} error={today.error} retry={today.reload} empty="Nothing is due today. Tell the assistant what you have on." />
        {items?.map((x, i) => <Row key={x.key} last={i === items.length - 1}><T tone={x.late ? "danger" : "soft"} style={{ width: 84 }}>{x.time}</T><T style={s.grow}>{x.label}</T></Row>)}
      </View>
      <View>
        <T size={20} weight="strong" accessibilityRole="header">Recent conversations</T>
        <Load data={recent.data} error={recent.error} retry={recent.reload} empty="Your conversations will be listed here." />
        {recent.data?.map((c, i) => (
          <Pressable key={c.id} accessibilityRole="button" onPress={() => router.navigate({ pathname: "/chat", params: { open: c.id, nonce: String(Date.now()) } })}>
            <Row last={i === recent.data!.length - 1}><T numberOfLines={1} style={s.grow}>{c.title}</T><T size={14} tone="soft">{when(c.updated_at)}</T></Row>
          </Pressable>
        ))}
      </View>
    </Screen>
  )
}
