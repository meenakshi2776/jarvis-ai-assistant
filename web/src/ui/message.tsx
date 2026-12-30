import { memo, useState } from "react"
import Markdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { Check, ChevronRight, CircleAlert, CircleHelp, Copy, Loader2, Volume2, X } from "lucide-react"
import type { Message, ToolExecution } from "@shared/types"
import { api, useAction, useToast } from "../app"
import { MessageFiles } from "./attach"

const ICON = { running: Loader2, succeeded: Check, failed: CircleAlert, needs_confirmation: CircleHelp, declined: X }
const WORD = { running: "Working", succeeded: "Done", failed: "Failed", needs_confirmation: "Needs your approval", declined: "Declined" }

/** Details the person needs to see before approving, such as the whole email. */
function Details({ tool }: { tool: ToolExecution }) {
  const rows = Object.entries(tool.arguments).filter(([k, v]) => v !== "" && k !== "id")
  return (
    <dl className="mt-2 space-y-1 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="flex gap-2"><dt className="w-20 shrink-0 capitalize text-soft">{k.replaceAll("_", " ")}</dt><dd className="min-w-0 whitespace-pre-wrap break-words">{String(v)}</dd></div>
      ))}
    </dl>
  )
}

export function ToolCard({ tool, onChange }: { tool: ToolExecution; onChange?: (tool: ToolExecution) => void }) {
  const { run, busy } = useAction()
  const [open, setOpen] = useState(false)
  const Icon = ICON[tool.status]
  const waiting = tool.status === "needs_confirmation"
  const decide = (approve: boolean) => void run(async () =>
    onChange?.(await api.post<ToolExecution>(`/api/activity/${tool.id}/decision`, { approve })))
  return (
    <div className={`my-2 rounded-md border px-3 py-2 ${waiting ? "border-signal" : "border-line"}`}>
      <button className="flex w-full items-center gap-2 text-left" onClick={() => setOpen(!open)} aria-expanded={open || waiting}>
        <Icon className={`size-4 shrink-0 ${tool.status === "running" ? "animate-spin" : tool.status === "failed" ? "text-danger" : tool.status === "succeeded" ? "text-good" : "text-signal-text"}`} aria-hidden />
        <span className="min-w-0 flex-1 break-words">{tool.label}</span>
        <span className="shrink-0 text-sm text-soft">{WORD[tool.status]}</span>
        {!waiting && <ChevronRight className={`size-4 shrink-0 text-soft transition-transform ${open ? "rotate-90" : ""}`} aria-hidden />}
      </button>
      {tool.status === "failed" && <p className="mt-1 text-sm text-danger">{tool.result}</p>}
      {(open || waiting) && <Details tool={tool} />}
      {open && !waiting && tool.status !== "failed" && <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words text-sm text-soft">{tool.result}</pre>}
      {waiting && (
        <div className="mt-3 flex gap-2">
          <button className="btn btn-main" disabled={busy} onClick={() => decide(true)}>Approve</button>
          <button className="btn btn-plain" disabled={busy} onClick={() => decide(false)}>Decline</button>
        </div>
      )}
    </div>
  )
}

export const Text = memo(function Text({ children }: { children: string }) {
  return (
    <div className="prose-chat break-words">
      <Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}
        components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> }}>
        {children}
      </Markdown>
    </div>
  )
})

export function Bubble({ message, speak, onTool }: {
  message: Message; speak: (text: string) => void; onTool: (tool: ToolExecution) => void
}) {
  const toast = useToast()
  if (message.role === "user") {
    return (
      <div className="space-y-2">
        <MessageFiles files={message.attachments} />
        {message.content && <div className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-lg rounded-br-sm bg-raised px-4 py-2.5">{message.content}</div>}
      </div>
    )
  }
  return (
    <div className="max-w-[72ch]">
      {message.tools.map((t) => <ToolCard key={t.id} tool={t} onChange={onTool} />)}
      {message.content && <Text>{message.content}</Text>}
      {message.status === "interrupted" && <p className="mt-1 text-sm text-soft">Stopped before the end.</p>}
      {message.content && (
        <div className="-ml-3 mt-1 flex">
          <button className="icon-btn" aria-label="Copy answer" onClick={() => {
            navigator.clipboard.writeText(message.content).then(() => toast("Copied"), () => toast("The browser blocked copying.", true))
          }}><Copy className="size-4" /></button>
          <button className="icon-btn" aria-label="Read aloud" onClick={() => speak(message.content)}><Volume2 className="size-4" /></button>
        </div>
      )}
    </div>
  )
}
