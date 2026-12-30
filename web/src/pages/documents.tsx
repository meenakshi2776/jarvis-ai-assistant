import { useRef, useState } from "react"
import { useNavigate } from "react-router"
import { Download, MessageCircle, Trash2, Upload } from "lucide-react"
import type { Doc } from "@shared/types"
import { when } from "@shared/time"
import { api, useAction, useData } from "../app"
import { ACCEPT, isPhoto, shrink } from "../ui/attach"
import { Confirm, LoadState, Page } from "../ui/kit"

const size = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`)

export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  Object.assign(document.createElement("a"), { href: url, download: name }).click()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

export function DocumentsPage() {
  const { data, error, reload } = useData<Doc[]>("/api/documents", ["documents"])
  const { run, busy } = useAction()
  const [removing, setRemoving] = useState<Doc | null>(null)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()
  const ask = (text: string, d: Doc) => void navigate("/chat", { state: { ask: text, attachments: [{ id: d.id, filename: d.filename, content_type: d.content_type }] } })
  const add = async (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) {
      const form = new FormData()
      await run(async () => { form.append("file", await shrink(file)); await api.post("/api/documents", form) }, `Added ${file.name}`)
    }
    if (input.current) input.current.value = ""
    void reload()
  }
  return (
    <Page title="Files" intro="Photos and documents you add here or in chat, up to 10 MB each. Ask about a document in any conversation, and answers name the file and page they came from.">
      <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void add(e.dataTransfer.files) }}
        className={`flex flex-wrap items-center gap-4 rounded-lg border-2 border-dashed p-6 ${over ? "border-signal bg-raised" : "border-line"}`}>
        <button className="btn btn-main" disabled={busy} onClick={() => input.current?.click()}><Upload className="size-4" aria-hidden /> {busy ? "Working" : "Add files"}</button>
        <span className="text-soft max-md:hidden">or drop them here</span>
        <input ref={input} type="file" multiple hidden accept={ACCEPT} aria-label="Add files" onChange={(e) => void add(e.target.files)} />
      </div>
      <LoadState error={error} retry={reload} loading={!data} empty={data?.length === 0 ? "No files yet." : undefined} />
      <ul className="mt-4 divide-y divide-line">
        {data?.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-x-2 py-2">
            <div className="min-w-48 flex-1">
              <p className="break-words">{d.filename}</p>
              <p className="text-sm text-soft">{d.pages > 1 ? `${d.pages} pages, ` : ""}{size(d.size_bytes)}, added {when(d.created_at)}</p>
            </div>
            <button className="btn text-signal-text" onClick={() => ask(isPhoto(d) ? "Describe this photo." : `Summarise the document “${d.filename}”.`, d)}><MessageCircle className="size-4" aria-hidden /> {isPhoto(d) ? "Describe" : "Summarise"}</button>
            <button className="icon-btn" aria-label={`Download ${d.filename}`} onClick={() => void run(async () => saveBlob(await (await api.response("GET", `/api/documents/${d.id}/file`)).blob(), d.filename))}><Download className="size-4" /></button>
            <button className="icon-btn" aria-label={`Delete ${d.filename}`} onClick={() => setRemoving(d)}><Trash2 className="size-4" /></button>
          </li>
        ))}
      </ul>
      {removing && <Confirm title="Delete file?" body={`“${removing.filename}” will be deleted. The assistant can no longer use it.`} action="Delete" onClose={() => setRemoving(null)}
        onYes={() => void run(() => api.delete(`/api/documents/${removing.id}`), "Deleted").then(reload)} />}
    </Page>
  )
}
