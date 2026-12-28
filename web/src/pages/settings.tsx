import { useEffect, useState, type ReactNode } from "react"
import { NavLink, useParams } from "react-router"
import { Pencil, Trash2 } from "lucide-react"
import type { Assistant, Integration, Me, Memory, SessionInfo, ToolExecution } from "@shared/types"
import { when } from "@shared/time"
import { api, useAction, useData, useMe, useSession, useToast } from "../app"
import { currentSubscription, disablePush, enablePush, pushSupported } from "../push"
import { Confirm, Dialog, Field, LoadState, Page, Toggle } from "../ui/kit"
import { ToolCard } from "../ui/message"
import { saveBlob } from "./documents"

const LANGUAGES = { "en-US": "English (US)", "en-GB": "English (UK)", "en-IN": "English (India)", "hi-IN": "हिन्दी", "te-IN": "తెలుగు", "ta-IN": "தமிழ்", "bn-IN": "বাংলা", "mr-IN": "मराठी", "kn-IN": "ಕನ್ನಡ", "ml-IN": "മലയാളം", "gu-IN": "ગુજરાતી", "es-ES": "Español", "fr-FR": "Français", "de-DE": "Deutsch", "pt-BR": "Português (Brasil)", "ar-SA": "العربية", "ja-JP": "日本語", "zh-CN": "中文" }

function useSave() {
  const { setMe } = useSession()
  const { run, busy } = useAction()
  return {
    busy,
    save: (section: "profile" | "assistant" | "notifications", body: Record<string, unknown>, done = "Saved") =>
      run(async () => setMe(await api.patch<Me>(`/api/me/${section}`, body)), done),
  }
}
const Block = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="border-t border-line py-6 first:border-0 first:pt-0"><h2 className="mb-4 text-xl">{title}</h2>{children}</section>
)

function AssistantTab() {
  const { assistant } = useMe()
  const { save, busy } = useSave()
  return (
    <form key={JSON.stringify(assistant)} className="space-y-5" onSubmit={(e) => {
      e.preventDefault()
      void save("assistant", Object.fromEntries(new FormData(e.currentTarget)))
    }}>
      <Field label="Name" hint="What the assistant is called on screen and in conversation. The spoken wake phrase does not change with it.">
        {(id) => <input id={id} name="name" className="field" defaultValue={assistant.name} maxLength={40} required />}
      </Field>
      <Field label="Greeting" hint="Shown on the home page. Leave it empty for a greeting that follows the time of day.">
        {(id) => <input id={id} name="greeting" className="field" defaultValue={assistant.greeting} maxLength={200} />}
      </Field>
      <Field label="Personality" hint="For example: calm and encouraging, with a dry sense of humour.">
        {(id) => <textarea id={id} name="personality" className="field" rows={3} defaultValue={assistant.personality} maxLength={500} />}
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Tone">{(id) => <select id={id} name="tone" className="field" defaultValue={assistant.tone}><option value="casual">Casual</option><option value="formal">Formal</option></select>}</Field>
        <Field label="Answers">{(id) => <select id={id} name="response_length" className="field" defaultValue={assistant.response_length}><option value="short">Short</option><option value="detailed">Detailed</option></select>}</Field>
      </div>
      <button className="btn btn-main" disabled={busy}>Save changes</button>
    </form>
  )
}

function VoiceTab() {
  const { assistant } = useMe()
  const { save } = useSave()
  const toast = useToast()
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([])
  const [rate, setRate] = useState(assistant.speech_rate)
  useEffect(() => {
    const synth = window.speechSynthesis
    if (!synth) return
    const load = () => setVoices(synth.getVoices())
    load()
    synth.addEventListener?.("voiceschanged", load)
    return () => synth.removeEventListener?.("voiceschanged", load)
  }, [])
  const own = voices.filter((v) => v.lang.replace("_", "-").startsWith(assistant.language.split("-")[0]))
  const change = (body: Partial<Assistant>) => void save("assistant", body)
  return (
    <div className="space-y-5">
      <Field label="Language" hint="Used for listening, speaking and answers.">
        {(id) => <select id={id} className="field" value={assistant.language} onChange={(e) => change({ language: e.target.value, voice: "" })}>{Object.entries(LANGUAGES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
      </Field>
      <Field label="Voice" hint={own.length ? "Voices belong to each device. Another device uses its own default when it does not have this one." : "This browser has no voice for this language, so it uses its default."}>
        {(id) => <select id={id} className="field" value={own.some((v) => v.voiceURI === assistant.voice) ? assistant.voice : ""} onChange={(e) => change({ voice: e.target.value })}><option value="">Device default</option>{own.map((v) => <option key={v.voiceURI} value={v.voiceURI}>{v.name}</option>)}</select>}
      </Field>
      <Field label={`Speaking speed: ${rate}%`}>
        {(id) => <input id={id} type="range" min={50} max={200} step={10} value={rate} className="h-11 w-full accent-[var(--signal)]" onChange={(e) => setRate(+e.target.value)} onPointerUp={() => change({ speech_rate: rate })} onKeyUp={() => change({ speech_rate: rate })} />}
      </Field>
      <button className="btn btn-plain" onClick={() => {
        if (!window.speechSynthesis) return toast("This browser cannot read text aloud.", true)
        const u = new SpeechSynthesisUtterance(`Hello, this is ${assistant.name}.`)
        const v = own.find((x) => x.voiceURI === assistant.voice)
        if (v) u.voice = v
        u.lang = v?.lang ?? assistant.language
        u.rate = rate / 100
        speechSynthesis.cancel(); speechSynthesis.speak(u)
      }}>Play a sample</button>
      <Toggle label="Read every answer aloud" hint="Answers to spoken questions are always read aloud." checked={assistant.speak_replies} onChange={(speak_replies) => change({ speak_replies })} />
      <Toggle label="Wake phrase in the Windows app" hint="Say “Hey Jarvis” instead of pressing the button. It is the only phrase the recogniser knows, and it works only in the Windows app while that is running." checked={assistant.wake_enabled} onChange={(wake_enabled) => change({ wake_enabled })} />
    </div>
  )
}

function MemoryTab() {
  const { assistant } = useMe()
  const { save } = useSave()
  const { data, error, reload } = useData<Memory[]>("/api/memories", ["memories"])
  const { run, busy } = useAction()
  const [editing, setEditing] = useState<Memory | null>(null)
  const [clearing, setClearing] = useState(false)
  return (
    <>
      <Toggle label="Use memory" hint="When this is on, the assistant can save lasting facts you tell it, and it takes them into account in every conversation." checked={assistant.memory_enabled} onChange={(memory_enabled) => void save("assistant", { memory_enabled })} />
      <form className="mt-4 flex gap-2" onSubmit={(e) => {
        e.preventDefault()
        const form = e.currentTarget
        const content = String(new FormData(form).get("content")).trim()
        if (content) void run(() => api.post("/api/memories", { content }), "Saved").then((ok) => { if (ok) { form.reset(); void reload() } })
      }}>
        <input name="content" className="field min-w-0 flex-1" placeholder="Something to remember about you" aria-label="New memory" maxLength={500} />
        <button className="btn btn-main" disabled={busy}>Add</button>
      </form>
      <LoadState error={error} retry={reload} loading={!data} empty={data?.length === 0 ? "Nothing is remembered yet." : undefined} />
      <ul className="mt-3 divide-y divide-line">
        {data?.map((m) => (
          <li key={m.id} className="flex items-center gap-1 py-1.5">
            <div className="min-w-0 flex-1"><p className="break-words">{m.content}</p><p className="text-sm text-soft">{m.source === "user" ? "Added by you" : "Saved from a conversation"}, {when(m.created_at)}</p></div>
            <button className="icon-btn" aria-label={`Edit: ${m.content}`} onClick={() => setEditing(m)}><Pencil className="size-4" /></button>
            <button className="icon-btn" aria-label={`Delete: ${m.content}`} onClick={() => void run(() => api.delete(`/api/memories/${m.id}`), "Deleted").then(reload)}><Trash2 className="size-4" /></button>
          </li>
        ))}
      </ul>
      {!!data?.length && <button className="btn btn-danger mt-5" onClick={() => setClearing(true)}>Delete all memories</button>}
      {clearing && <Confirm title="Delete all memories?" body="The assistant will forget everything saved about you. This cannot be undone." action="Delete all" onClose={() => setClearing(false)} onYes={() => void run(() => api.delete("/api/memories"), "Deleted").then(reload)} />}
      {editing && (
        <Dialog title="Edit memory" onClose={() => setEditing(null)}>
          <form onSubmit={(e) => {
            e.preventDefault()
            const content = String(new FormData(e.currentTarget).get("content")).trim()
            if (content) void run(() => api.patch(`/api/memories/${editing.id}`, { content }), "Saved").then(reload)
            setEditing(null)
          }}>
            <textarea name="content" className="field" rows={3} defaultValue={editing.content} maxLength={500} aria-label="Memory" autoFocus />
            <button className="btn btn-main mt-4 w-full">Save changes</button>
          </form>
        </Dialog>
      )}
    </>
  )
}

function NotificationsTab() {
  const { notifications: n } = useMe()
  const { save } = useSave()
  const toast = useToast()
  const [push, setPush] = useState<boolean | null>(null)
  useEffect(() => { currentSubscription().then((s) => setPush(!!s), () => setPush(false)) }, [])
  const set = (body: Record<string, unknown>) => void save("notifications", body)
  return (
    <>
      <Toggle label="Reminders" checked={n.reminders} onChange={(reminders) => set({ reminders })} />
      <Toggle label="Tasks that are due soon" hint="Half an hour before the due time." checked={n.tasks} onChange={(tasks) => set({ tasks })} />
      <Toggle label="Announcements" hint="News about this service from its administrator." checked={n.updates} onChange={(updates) => set({ updates })} />
      <Toggle label="Daily briefing" hint="Your tasks and reminders for the day." checked={n.briefing} onChange={(briefing) => set({ briefing })} />
      {n.briefing && <div className="max-w-40 pb-2"><Field label="Briefing time">{(id) => <input id={id} type="time" className="field" defaultValue={n.briefing_time} onBlur={(e) => { if (e.target.value && e.target.value !== n.briefing_time) set({ briefing_time: e.target.value }) }} />}</Field></div>}
      <div className="mt-4 border-t border-line pt-4">
        <Toggle label="Notify me in this browser" disabled={!pushSupported() || push === null} checked={!!push}
          hint={pushSupported() ? "Shows notifications even when this page is closed. Your browser will ask for permission." : "This browser does not support push notifications."}
          onChange={async (on) => {
            try { await (on ? enablePush() : disablePush()); setPush(on); toast(on ? "Notifications are on in this browser" : "Notifications are off in this browser") }
            catch (e) { toast(e instanceof Error ? e.message : "That did not work.", true) }
          }} />
      </div>
    </>
  )
}

const PROVIDERS = { groq: "Groq", gemini: "Google Gemini", openai: "OpenAI", anthropic: "Anthropic", openrouter: "OpenRouter" }

function ConnectionsTab() {
  const { data, error, reload } = useData<Integration[]>("/api/integrations", ["integrations"])
  const { run, busy } = useAction()
  if (!data) return <LoadState error={error} retry={reload} loading />
  const llm = data.find((i) => i.service === "llm")!
  const google = [
    { service: "gmail", name: "Gmail", use: "Search your mail, and send mail after you approve it." },
    { service: "google_calendar", name: "Google Calendar", use: "Read your events, and add events after you approve them." },
  ].map((g) => ({ ...g, ...data.find((i) => i.service === g.service)! }))
  const disconnect = (service: string) => void run(() => api.delete(`/api/integrations/${service}`), "Disconnected").then(reload)
  return (
    <>
      <Block title="Google">
        <ul className="divide-y divide-line">
          {google.map((g) => (
            <li key={g.service} className="flex flex-wrap items-center gap-3 py-3">
              <div className="min-w-56 flex-1"><p className="font-semibold">{g.name}</p><p className="text-sm text-soft">{g.connected ? `Connected as ${g.account}` : g.available ? g.use : "Not set up on this server. The administrator has to add Google credentials first."}</p></div>
              {g.connected ? <button className="btn btn-plain" disabled={busy} onClick={() => disconnect(g.service)}>Disconnect</button>
                : <button className="btn btn-plain" disabled={busy || !g.available} onClick={() => void run(async () => { location.href = (await api.post<{ url: string }>(`/api/integrations/google/${g.service}/start`)).url })}>Connect</button>}
            </li>
          ))}
        </ul>
      </Block>
      <Block title="Your own AI key">
        <p className="mb-4 max-w-prose text-soft">Optional. With a key of your own, conversations use your account at that provider and the daily message limit does not apply. The key is tested, then stored encrypted.</p>
        {llm.connected ? (
          <div className="flex flex-wrap items-center gap-4"><p>{PROVIDERS[llm.provider as keyof typeof PROVIDERS] ?? llm.provider}, model {llm.model}, key ending {llm.account.slice(1)}</p><button className="btn btn-plain" disabled={busy} onClick={() => disconnect("llm")}>Remove key</button></div>
        ) : (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => {
            e.preventDefault()
            void run(() => api.put("/api/integrations/llm", Object.fromEntries(new FormData(e.currentTarget))), "Key works and is saved").then(reload)
          }}>
            <Field label="Provider">{(id) => <select id={id} name="provider" className="field">{Object.entries(PROVIDERS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
            <Field label="Model" hint="The exact model ID from the provider's documentation.">{(id) => <input id={id} name="model" className="field" required maxLength={120} autoComplete="off" />}</Field>
            <div className="sm:col-span-2"><Field label="API key">{(id) => <input id={id} name="api_key" type="password" className="field" required minLength={8} maxLength={400} autoComplete="off" />}</Field></div>
            <button className="btn btn-main w-fit" disabled={busy}>{busy ? "Testing the key" : "Test and save"}</button>
          </form>
        )}
      </Block>
    </>
  )
}

function ActivityTab() {
  const { data, error, reload } = useData<ToolExecution[]>("/api/activity", ["activity"])
  return (
    <>
      <p className="mb-2 max-w-prose text-soft">Everything the assistant did or tried to do, newest first.</p>
      <LoadState error={error} retry={reload} loading={!data} empty={data?.length === 0 ? "Nothing yet." : undefined} />
      {data?.map((t) => <div key={t.id}><ToolCard tool={t} onChange={() => void reload()} /><p className="-mt-1 mb-3 text-sm text-soft">{when(t.created_at)}</p></div>)}
    </>
  )
}

function AccountTab() {
  const me = useMe()
  const { leave } = useSession()
  const { save } = useSave()
  const { run, busy } = useAction()
  const sessions = useData<SessionInfo[]>("/api/auth/sessions", [])
  const [deleting, setDeleting] = useState(false)
  const zones = Intl.supportedValuesOf?.("timeZone") ?? []
  return (
    <>
      <Block title="Profile">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void save("profile", Object.fromEntries(new FormData(e.currentTarget))) }}>
          <Field label="Name">{(id) => <input id={id} name="display_name" className="field" defaultValue={me.profile.display_name} maxLength={80} required />}</Field>
          <Field label="Timezone" hint="Reminders and briefings follow this.">{(id) => <select id={id} name="timezone" className="field" defaultValue={me.profile.timezone}>{[...new Set([me.profile.timezone, "UTC", ...zones])].map((z) => <option key={z}>{z}</option>)}</select>}</Field>
          <button className="btn btn-main">Save changes</button>
        </form>
        <div className="mt-4"><Toggle label="Light theme" checked={me.profile.theme === "light"} onChange={(on) => void save("profile", { theme: on ? "light" : "dark" })} /></div>
        <p className="mt-3 text-soft">Signed in as {me.email}.{!me.email_verified && <> This address is not confirmed. <button className="font-semibold text-signal-text underline underline-offset-4" onClick={() => void run(() => api.post("/api/auth/verify/resend"), "Link sent. Check your email.")}>Send confirmation link</button></>}</p>
      </Block>
      <Block title="Password">
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => {
          e.preventDefault()
          const form = e.currentTarget
          void run(() => api.post("/api/auth/password", Object.fromEntries(new FormData(form))), "Password changed. Other devices were signed out.").then((ok) => { if (ok) { form.reset(); void sessions.reload() } })
        }}>
          <Field label="Current password">{(id) => <input id={id} name="current_password" type="password" className="field" autoComplete="current-password" required />}</Field>
          <Field label="New password" hint="At least 10 characters.">{(id) => <input id={id} name="new_password" type="password" className="field" autoComplete="new-password" minLength={10} maxLength={128} required />}</Field>
          <button className="btn btn-plain w-fit" disabled={busy}>Change password</button>
        </form>
      </Block>
      <Block title="Signed-in devices">
        <LoadState error={sessions.error} retry={sessions.reload} loading={!sessions.data} />
        <ul className="divide-y divide-line">
          {sessions.data?.map((s) => (
            <li key={s.id} className="flex min-h-14 items-center justify-between gap-4 py-2">
              <span>{s.device}<span className="block text-sm text-soft">{s.current ? "This device" : `Last used ${when(s.rotated_at)}`}</span></span>
              {!s.current && <button className="btn btn-plain" onClick={() => void run(() => api.delete(`/api/auth/sessions/${s.id}`), "Signed out").then(sessions.reload)}>Sign out</button>}
            </li>
          ))}
        </ul>
        <button className="btn btn-plain mt-3" onClick={() => void leave()}>Sign out of this device</button>
      </Block>
      <Block title="Your data">
        <div className="flex flex-wrap gap-3">
          <button className="btn btn-plain" disabled={busy} onClick={() => void run(async () => saveBlob(await (await api.response("GET", "/api/me/export")).blob(), "jarvis-data.json"))}>Download my data</button>
          <button className="btn btn-danger" onClick={() => setDeleting(true)}>Delete account</button>
        </div>
      </Block>
      {deleting && (
        <Dialog title="Delete your account?" onClose={() => setDeleting(false)}>
          <form className="space-y-4" onSubmit={(e) => {
            e.preventDefault()
            const password = new FormData(e.currentTarget).get("password") as string
            void run(() => api.post("/api/me/delete", { password }), "Account deleted").then((ok) => { if (ok) void leave() })
          }}>
            <p className="text-soft">Your conversations, memories, tasks, reminders, files and connections will be deleted. This cannot be undone.</p>
            <Field label="Password">{(id) => <input id={id} name="password" type="password" className="field" autoComplete="current-password" required />}</Field>
            <button className="btn btn-danger w-full" disabled={busy}>Delete account and data</button>
          </form>
        </Dialog>
      )}
    </>
  )
}

const TABS = {
  assistant: ["Assistant", AssistantTab], voice: ["Voice", VoiceTab], memory: ["Memory", MemoryTab],
  notifications: ["Notifications", NotificationsTab], connections: ["Connections", ConnectionsTab],
  activity: ["Activity", ActivityTab], account: ["Account", AccountTab],
} as const

export function SettingsPage() {
  const { tab = "assistant" } = useParams()
  const [title, Tab] = TABS[tab as keyof typeof TABS] ?? TABS.assistant
  return (
    <Page title="Settings">
      <div className="grid gap-x-12 gap-y-6 md:grid-cols-[11rem_minmax(0,1fr)]">
        <nav aria-label="Settings" className="flex gap-1 overflow-x-auto md:flex-col">
          {Object.entries(TABS).map(([key, [label]]) => (
            <NavLink key={key} to={`/settings/${key}`} className={`flex min-h-11 shrink-0 items-center rounded-md px-3 ${label === title ? "bg-raised font-semibold" : "text-soft hover:text-ink"}`}>{label}</NavLink>
          ))}
        </nav>
        <div className="min-w-0 max-w-2xl"><Tab /></div>
      </div>
    </Page>
  )
}
