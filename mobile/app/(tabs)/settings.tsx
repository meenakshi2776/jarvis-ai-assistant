import { useEffect, useState } from "react"
import { Alert, Linking, View } from "react-native"
import type { Assistant, Me, Memory } from "@shared/types"
import { askForNotifications, clearPhone, notificationsAllowed, registerPush } from "../../src/reminders"
import { API_URL, api, attempt, useData, useMe, useSession } from "../../src/session"
import { Button, Choice, Field, IconButton, Load, Row, s, Screen, T, Toggle } from "../../src/ui"

const LANGUAGES = { "en-US": "English (US)", "en-IN": "English (India)", "en-GB": "English (UK)", "hi-IN": "हिन्दी", "te-IN": "తెలుగు", "ta-IN": "தமிழ்", "es-ES": "Español", "fr-FR": "Français", "de-DE": "Deutsch" }
const SPEEDS = { "70": "Slow", "100": "Normal", "130": "Fast", "160": "Very fast" }

export default function Settings() {
  const me = useMe()
  const { setMe, leave } = useSession()
  const memories = useData<Memory[]>("/api/memories", ["memories"])
  const [name, setName] = useState(me.assistant.name)
  const [personality, setPersonality] = useState(me.assistant.personality)
  const [memory, setMemory] = useState("")
  const [password, setPassword] = useState<string | null>(null)
  const [allowed, setAllowed] = useState(true)
  useEffect(() => { void notificationsAllowed().then(setAllowed) }, [])
  useEffect(() => { setName(me.assistant.name); setPersonality(me.assistant.personality) }, [me.assistant.name, me.assistant.personality])
  const save = (section: string, body: Record<string, unknown>) => attempt(async () => setMe(await api.patch<Me>(`/api/me/${section}`, body)))
  const assistant = (body: Partial<Assistant>) => void save("assistant", body)
  const n = me.notifications
  const a = me.assistant
  const languages = a.language in LANGUAGES ? LANGUAGES : { ...LANGUAGES, [a.language]: a.language }
  const speeds = String(a.speech_rate) in SPEEDS ? SPEEDS : { ...SPEEDS, [a.speech_rate]: `${a.speech_rate}%` }
  const Heading = ({ children }: { children: string }) => <T size={20} weight="strong" accessibilityRole="header" style={{ marginTop: 16 }}>{children}</T>

  return (
    <Screen title="Settings">
      <Heading>Assistant</Heading>
      <Field label="Name" value={name} onChangeText={setName} maxLength={40} />
      <Field label="Personality" value={personality} onChangeText={setPersonality} maxLength={500} multiline hint="For example: calm and encouraging, with a dry sense of humour." />
      {(name !== a.name || personality !== a.personality) && <Button label="Save changes" disabled={!name.trim()} onPress={() => assistant({ name: name.trim(), personality })} />}
      <Choice label="Tone" value={a.tone} options={{ casual: "Casual", formal: "Formal" }} onChange={(tone) => assistant({ tone })} />
      <Choice label="Answers" value={a.response_length} options={{ short: "Short", detailed: "Detailed" }} onChange={(response_length) => assistant({ response_length })} />

      <Heading>Voice</Heading>
      <Choice label="Language" value={a.language} options={languages as Record<string, string>} onChange={(language) => assistant({ language, voice: "" })} />
      <Choice label="Speaking speed" value={String(a.speech_rate)} options={speeds as Record<string, string>} onChange={(rate) => assistant({ speech_rate: Number(rate) })} />
      <Toggle label="Read every answer aloud" hint="Answers to spoken questions are always read aloud." value={a.speak_replies} onChange={(speak_replies) => assistant({ speak_replies })} />
      <T size={14} tone="soft">The phone listens only while you press the talk button with the app open. It uses the voice chosen in the phone's text-to-speech settings.</T>

      <Heading>Notifications</Heading>
      {!allowed && <Button kind="plain" label="Allow notifications on this phone" onPress={() => void askForNotifications().then((ok) => { setAllowed(ok); if (ok) void registerPush(); else void Linking.openSettings() })} />}
      <Toggle label="Reminders" value={n.reminders} onChange={(reminders) => void save("notifications", { reminders })} />
      <Toggle label="Tasks that are due soon" value={n.tasks} onChange={(tasks) => void save("notifications", { tasks })} />
      <Toggle label="Daily briefing" hint={`At ${n.briefing_time}. Change the time in the web app.`} value={n.briefing} onChange={(briefing) => void save("notifications", { briefing })} />

      <Heading>Memory</Heading>
      <Toggle label="Use memory" hint="The assistant can save lasting facts you tell it." value={a.memory_enabled} onChange={(memory_enabled) => assistant({ memory_enabled })} />
      <Field label="Something to remember" value={memory} onChangeText={setMemory} maxLength={500} />
      {!!memory.trim() && <Button label="Add" onPress={() => void attempt(() => api.post("/api/memories", { content: memory.trim() })).then((ok) => { if (ok) { setMemory(""); void memories.reload() } })} />}
      <Load data={memories.data} error={memories.error} retry={memories.reload} empty="Nothing is remembered yet." />
      {memories.data?.map((m) => <Row key={m.id}><T style={s.grow}>{m.content}</T><IconButton name="trash-outline" size={18} label={`Forget: ${m.content}`} onPress={() => void attempt(() => api.delete(`/api/memories/${m.id}`)).then(memories.reload)} /></Row>)}

      <Heading>Account</Heading>
      <T tone="soft">Signed in as {me.email}.</T>
      <Toggle label="Light theme" value={me.profile.theme === "light"} onChange={(on) => void save("profile", { theme: on ? "light" : "dark" })} />
      <Button kind="plain" label="Google and AI connections" icon="open-outline" onPress={() => void Linking.openURL(`${API_URL}/settings/connections`)} />
      <Button kind="plain" label="Password and devices" icon="open-outline" onPress={() => void Linking.openURL(`${API_URL}/settings/account`)} />
      <Button kind="plain" label="Sign out" onPress={() => void clearPhone().then(leave)} />
      {password === null ? <Button kind="danger" label="Delete account" onPress={() => setPassword("")} /> : (
        <View style={{ gap: 12 }}>
          <T tone="soft">Your conversations, memories, tasks, reminders, files and connections will be deleted. This cannot be undone.</T>
          <Field label="Password" secureTextEntry value={password} onChangeText={setPassword} autoComplete="current-password" />
          <Button kind="danger" label="Delete account and data" disabled={!password} onPress={() => void attempt(() => api.post("/api/me/delete", { password })).then((ok) => { if (ok) void clearPhone().then(leave).then(() => Alert.alert("Account deleted")) })} />
          <Button kind="plain" label="Keep my account" onPress={() => setPassword(null)} />
        </View>
      )}
    </Screen>
  )
}
