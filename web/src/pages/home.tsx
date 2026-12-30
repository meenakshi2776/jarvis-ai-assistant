import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router"
import { ArrowUp } from "lucide-react"
import type { Conversation, Today } from "@shared/types"
import { clock, greeting, when } from "@shared/time"
import { useData, useLiveState, useMe, useToast } from "../app"
import { Dial, type DayMark } from "../ui/dial"
import { AttachButton, AttachmentTray, dropAndPaste, useAttachments } from "../ui/attach"
import { LoadState } from "../ui/kit"
import { useVoice } from "../voice"

const STATUS = { online: "Ready", connecting: "Connecting", offline: "Offline, reconnecting" }
const QUICK = ["Plan my day", "What's the weather in ", "Remind me to ", "Add a task to "]

export function HomePage() {
  const me = useMe()
  const navigate = useNavigate()
  const toast = useToast()
  const connection = useLiveState()
  const [now, setNow] = useState(new Date())
  const [text, setText] = useState("")
  const today = useData<Today>("/api/me/today", ["tasks", "reminders", "settings"])
  const recent = useData<Conversation[]>("/api/conversations?limit=4", ["conversations"])
  const files = useAttachments()
  const ask = (question: string, spoken = false) => void navigate("/chat", { state: { ask: question, spoken, attachments: files.take() } })
  const voice = useVoice(me.assistant, (heard) => ask(heard, true), (message) => toast(message, true))

  useEffect(() => { const t = setInterval(() => setNow(new Date()), 30000); return () => clearInterval(t) }, [])

  const day = today.data
  const marks: DayMark[] = day ? [
    ...day.tasks.filter((t) => t.due_at).map((t) => ({ at: new Date(t.due_at!), label: t.title, kind: "task" as const })),
    ...day.reminders.map((r) => ({ at: new Date(r.remind_at), label: r.text, kind: "reminder" as const })),
  ].sort((a, b) => +a.at - +b.at) : []
  const floating = day?.tasks.filter((t) => !t.due_at) ?? []

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-6 md:px-8 md:py-10">
      <h1 className="text-3xl md:text-4xl">{me.assistant.greeting || `${greeting(now)}, ${me.profile.display_name}`}</h1>
      <p className="mt-1.5 text-soft">{me.assistant.name}: {voice.interim || (voice.state === "listening" ? "Listening" : STATUS[connection])}</p>

      <div className="mt-6 grid gap-x-12 gap-y-8 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <Dial voice={voice} marks={marks} now={now} />
        <section aria-labelledby="day" className="min-w-0">
          <h2 id="day" className="text-xl">Today</h2>
          <LoadState error={today.error} retry={today.reload} loading={!day}
            empty={day && !marks.length && !floating.length && !day.overdue.length ? "Nothing is due today. Tell the assistant what you have on, or add a task yourself." : undefined} />
          <ul className="mt-2 divide-y divide-line">
            {day?.overdue.map((t) => (
              <li key={t.id} className="flex gap-4 py-2.5"><span className="w-20 shrink-0 text-danger">Overdue</span><span className="min-w-0 break-words">{t.title}</span></li>
            ))}
            {marks.map((m, i) => (
              <li key={i} className="flex gap-4 py-2.5">
                <time className="w-20 shrink-0 tabular-nums text-soft">{clock(m.at)}</time>
                <span className="min-w-0 break-words">{m.label}</span>
                <span className="ml-auto shrink-0 text-sm text-soft">{m.kind === "task" ? "Task" : "Reminder"}</span>
              </li>
            ))}
            {floating.map((t) => (
              <li key={t.id} className="flex gap-4 py-2.5"><span className="w-20 shrink-0 text-soft">Started</span><span className="min-w-0 break-words">{t.title}</span></li>
            ))}
          </ul>
          <Link to="/tasks" className="mt-2 inline-flex min-h-11 items-center font-semibold text-signal-text underline underline-offset-4">
            {day?.undated ? `Open all tasks (${day.undated} without a date)` : "Open all tasks"}
          </Link>
        </section>
      </div>

      <form className="mt-8" {...dropAndPaste(files)} onSubmit={(e) => {
        e.preventDefault()
        if (!files.uploading && (text.trim() || files.items.length)) ask(text.trim())
      }}>
        <AttachmentTray files={files} />
        <div className="flex gap-2">
        <AttachButton files={files} />
        <input id="ask" className="field min-w-0 flex-1 bg-panel text-lg" value={text} onChange={(e) => setText(e.target.value)}
          maxLength={8000} placeholder={`Ask ${me.assistant.name} anything`} aria-label={`Ask ${me.assistant.name}`} />
        <button className="btn btn-main w-13 px-0" aria-label="Send" disabled={(!text.trim() && !files.items.length) || files.uploading}><ArrowUp className="size-5" /></button>
        </div>
      </form>
      <div className="mt-3 flex flex-wrap gap-2">
        {QUICK.map((q) => (
          <button key={q} className="btn btn-plain font-normal text-soft" onClick={() => {
            if (!q.endsWith(" ")) return ask(q)
            setText(q); document.getElementById("ask")?.focus()
          }}>{q.trim()}</button>
        ))}
      </div>

      <section aria-labelledby="recent" className="mt-10">
        <h2 id="recent" className="text-xl">Recent conversations</h2>
        <LoadState error={recent.error} retry={recent.reload} loading={!recent.data}
          empty={recent.data?.length === 0 ? "Your conversations will be listed here." : undefined} />
        <ul className="mt-2 divide-y divide-line">
          {recent.data?.map((c) => (
            <li key={c.id}>
              <Link to={`/chat/${c.id}`} className="flex min-h-12 items-center justify-between gap-4 py-2 hover:text-signal-text">
                <span className="truncate">{c.title}</span><time className="shrink-0 text-sm text-soft">{when(c.updated_at)}</time>
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
