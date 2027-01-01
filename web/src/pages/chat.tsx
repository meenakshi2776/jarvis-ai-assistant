import { useEffect, useReducer, useRef, useState } from "react"
import { Link, useLocation, useNavigate, useParams } from "react-router"
import { ArrowUp, History, Loader2, Mic, Pencil, Plus, Search, Square, Trash2, VolumeX } from "lucide-react"
import { chatReducer, emptyChat, progressText } from "@shared/chat"
import type { Attachment, Conversation, ConversationDetail } from "@shared/types"
import { when } from "@shared/time"
import { api, errorText, live, useAction, useData, useLiveState, useMe, useToast } from "../app"
import { AttachButton, AttachmentTray, dropAndPaste, useAttachments } from "../ui/attach"
import { Confirm, Dialog, LoadState } from "../ui/kit"
import { Bubble, Text, ToolCard } from "../ui/message"
import { useTalkButton, useVoice } from "../voice"

function List({ current, onPick }: { current: string | null; onPick?: () => void }) {
  const [q, setQ] = useState("")
  const [search, setSearch] = useState("")
  const [renaming, setRenaming] = useState<Conversation | null>(null)
  const [removing, setRemoving] = useState<Conversation | null>(null)
  const { run } = useAction()
  const navigate = useNavigate()
  useEffect(() => { const t = setTimeout(() => setSearch(q.trim()), 250); return () => clearTimeout(t) }, [q])
  const { data, error, reload } = useData<Conversation[]>(`/api/conversations?limit=100&q=${encodeURIComponent(search)}`, ["conversations"])
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <Link to="/chat" onClick={onPick} className="btn btn-plain mb-3"><Plus className="size-4" aria-hidden /> New conversation</Link>
      <div className="relative mb-2">
        <Search className="absolute left-3 top-3.5 size-4 text-soft" aria-hidden />
        <input className="field pl-9" type="search" placeholder="Search conversations" aria-label="Search conversations" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <LoadState error={error} retry={reload} loading={!data} empty={data?.length === 0 ? (search ? "Nothing matches that search." : "No conversations yet.") : undefined} />
      <ul className="min-h-0 flex-1 overflow-y-auto">
        {data?.map((c) => (
          <li key={c.id} className={`group flex items-center rounded-md ${c.id === current ? "bg-raised" : "hover:bg-panel"}`}>
            <Link to={`/chat/${c.id}`} onClick={onPick} className="min-w-0 flex-1 px-3 py-2">
              <span className="block truncate">{c.title}</span>
              <span className="block truncate text-sm text-soft">{c.snippet || when(c.updated_at)}</span>
            </Link>
            <div className="flex shrink-0 md:opacity-0 md:group-focus-within:opacity-100 md:group-hover:opacity-100">
              <button className="icon-btn size-9" aria-label={`Rename ${c.title}`} onClick={() => setRenaming(c)}><Pencil className="size-4" /></button>
              <button className="icon-btn size-9" aria-label={`Delete ${c.title}`} onClick={() => setRemoving(c)}><Trash2 className="size-4" /></button>
            </div>
          </li>
        ))}
      </ul>
      {renaming && (
        <Dialog title="Rename conversation" onClose={() => setRenaming(null)}>
          <form onSubmit={(e) => {
            e.preventDefault()
            const title = String(new FormData(e.currentTarget).get("title")).trim()
            if (title) void run(() => api.patch(`/api/conversations/${renaming.id}`, { title }), "Renamed")
            setRenaming(null)
          }}>
            <input name="title" className="field" defaultValue={renaming.title} maxLength={120} aria-label="Name" autoFocus />
            <button className="btn btn-main mt-4 w-full">Rename</button>
          </form>
        </Dialog>
      )}
      {removing && (
        <Confirm title="Delete conversation?" body={`“${removing.title}” and its messages will be deleted from all your devices.`} action="Delete"
          onClose={() => setRemoving(null)}
          onYes={() => void run(() => api.delete(`/api/conversations/${removing.id}`), "Deleted").then((ok) => { if (ok && removing.id === current) void navigate("/chat") })} />
      )}
    </div>
  )
}

export function ChatPage() {
  const { id } = useParams()
  const me = useMe()
  const location = useLocation()
  const navigate = useNavigate()
  const toast = useToast()
  const connection = useLiveState()
  const [chat, dispatch] = useReducer(chatReducer, emptyChat)
  const [loading, setLoading] = useState(false)
  const [text, setText] = useState("")
  const [drawer, setDrawer] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const spoken = useRef(false)
  const chatRef = useRef(chat)
  chatRef.current = chat

  const files = useAttachments()
  const voice = useVoice(me.assistant, (heard) => send(heard, true), (message) => toast(message, true))
  const talk = useTalkButton(voice)
  const speak = useRef(voice.speak)
  speak.current = voice.speak
  const speakReplies = useRef(false)
  speakReplies.current = me.assistant.speak_replies

  function send(message: string, bySpeech = false, given?: Attachment[]) {
    message = message.trim()
    if ((!message && !files.items.length && !given?.length) || chatRef.current.draft) return
    if (files.uploading) {
      setText(message)
      return toast("Wait for the upload to finish, then send again.", true)
    }
    voice.silence()
    const attachments = given ?? files.items.map((i) => i.doc!)
    if (!live.send({ type: "chat", text: message, conversation_id: chatRef.current.conversationId, attachments: attachments.map((a) => a.id) })) {
      setText(message)
      return toast("Not connected yet. Your message is kept; send it again in a moment.", true)
    }
    spoken.current = bySpeech
    pinned.current = true
    setText("")
    if (!given) files.take()
    dispatch({ type: "send", text: message, attachments })
  }

  useEffect(() => live.on((event) => {
    if (!event.type.startsWith("chat.")) return
    const active = chatRef.current.draft
    dispatch(event)
    if (!active) return
    if (event.type === "chat.started") void navigate(`/chat/${event.conversation_id}`, { replace: true })
    if (event.type === "chat.done" && (spoken.current || speakReplies.current)) speak.current(event.message.content)
  }), [navigate])

  // Load the conversation in the address, unless it is the one already on screen.
  useEffect(() => {
    if (!id) {
      if (chatRef.current.conversationId) dispatch({ type: "reset" })
      return
    }
    if (id === chatRef.current.conversationId) return
    let current = true
    setLoading(true)
    pinned.current = true
    api.get<ConversationDetail>(`/api/conversations/${id}`)
      .then((c) => { if (current) dispatch({ type: "load", id, messages: c.messages }) })
      .catch((e) => { if (current) { toast(errorText(e), true); void navigate("/chat", { replace: true }) } })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [id, navigate, toast])

  // A question typed or spoken on the home page arrives through the navigation state.
  useEffect(() => {
    const state = location.state as { ask?: string; spoken?: boolean; attachments?: Attachment[] } | null
    if ((!state?.ask && !state?.attachments?.length) || connection !== "online") return
    void navigate(location.pathname, { replace: true, state: null })
    send(state.ask ?? "", state.spoken, state.attachments ?? [])
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state, connection])

  useEffect(() => { if (connection === "offline") dispatch({ type: "lost" }) }, [connection])
  useEffect(() => { if (pinned.current) end.current?.scrollIntoView?.({ block: "end" }) }, [chat])

  const draft = chat.draft
  return (
    <div className="flex min-h-0 flex-1">
      <aside className="hidden w-72 shrink-0 flex-col border-r border-line p-3 lg:flex"><List current={chat.conversationId} /></aside>
      {drawer && <Dialog title="Conversations" onClose={() => setDrawer(false)}><div className="flex h-[65vh]"><List current={chat.conversationId} onPick={() => setDrawer(false)} /></div></Dialog>}
      <section className="flex min-w-0 flex-1 flex-col" aria-label="Conversation" {...dropAndPaste(files)}>
        <div className="flex items-center justify-between border-b border-line px-2 lg:hidden">
          <button className="btn text-soft" onClick={() => setDrawer(true)}><History className="size-5" aria-hidden /> Conversations</button>
          <Link to="/chat" className="btn text-soft"><Plus className="size-5" aria-hidden /> New</Link>
        </div>
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" onScroll={() => {
          const s = scroller.current!
          pinned.current = s.scrollHeight - s.scrollTop - s.clientHeight < 80
        }}>
          <div className="mx-auto max-w-3xl space-y-6 px-4 py-6">
            {loading && <p className="text-soft">Loading</p>}
            {!loading && !chat.messages.length && (
              <div className="pt-[12vh]">
                <h1 className="text-3xl">What can I do for you?</h1>
                <p className="mt-2 max-w-prose text-soft">Ask a question, or have {me.assistant.name} set a reminder, add a task, check the weather, or look at a photo or file you attach.</p>
              </div>
            )}
            {chat.messages.map((m) => <Bubble key={m.id} message={m} speak={voice.speak} onTool={(tool) => dispatch({ type: "tool", tool })} />)}
            {draft && (
              <div className="max-w-[72ch]" aria-busy="true">
                {draft.tools.map((t) => <ToolCard key={t.id} tool={t} onChange={(tool) => dispatch({ type: "chat.tool", tool })} />)}
                {draft.text && <Text>{draft.text}</Text>}
                {draft.thinking && <p className="mt-1 flex items-center gap-2 text-soft"><Loader2 className="size-4 animate-spin" aria-hidden /> {progressText(draft)}</p>}
              </div>
            )}
            {chat.error && <p role="alert" className="rounded-md border border-danger px-4 py-3">{chat.error}{chat.error.includes("API key") && <> <Link to="/settings/connections" className="font-semibold text-signal-text underline">Open settings</Link></>}</p>}
            <div ref={end} />
          </div>
        </div>
        <form className="mx-auto w-full max-w-3xl px-4 pb-4 pt-2" onSubmit={(e) => { e.preventDefault(); send(text) }}>
          {voice.state === "listening" && <p className="pb-2 text-signal-text" role="status">{voice.interim || "Listening. Tap the microphone when you finish."}</p>}
          <div className="rounded-lg border border-line bg-panel p-1.5 focus-within:border-signal">
          <AttachmentTray files={files} />
          <div className="flex items-end gap-1">
            <AttachButton files={files} />
            <textarea className="max-h-40 min-h-11 min-w-0 flex-1 resize-none bg-transparent px-2.5 py-2.5 field-sizing-content outline-none placeholder:text-soft" rows={1}
              value={text} maxLength={8000} onChange={(e) => setText(e.target.value)} aria-label="Message" placeholder={`Message ${me.assistant.name}`}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(text) } }} />
            <button type="button" {...talk} disabled={voice.state === "working"}
              className={`icon-btn touch-none ${voice.state === "listening" || voice.state === "speaking" ? "bg-signal text-[#1b1403] hover:bg-signal hover:text-[#1b1403]" : ""}`}
              aria-label={{ idle: "Talk", listening: "Finish talking", working: "Reading your recording", speaking: "Stop speaking" }[voice.state]}>
              {voice.state === "speaking" ? <VolumeX className="size-5" /> : voice.state === "working" ? <Loader2 className="size-5 animate-spin" /> : <Mic className="size-5" />}
            </button>
            {draft
              ? <button type="button" className="btn btn-plain w-11 px-0" aria-label="Stop answering" onClick={() => live.send({ type: "chat.cancel" })}><Square className="size-4" /></button>
              : <button className="btn btn-main w-11 px-0" aria-label="Send" disabled={(!text.trim() && !files.items.length) || files.uploading}><ArrowUp className="size-5" /></button>}
          </div>
          </div>
        </form>
      </section>
    </div>
  )
}
