import { useEffect, useRef, useState } from "react"
import { FileText, ImageOff, Loader2, Paperclip, X } from "lucide-react"
import type { Attachment, Doc } from "@shared/types"
import { api, errorText, useToast } from "../app"
import { saveBlob } from "../pages/documents"
import { Dialog } from "./kit"

export const ACCEPT = "image/*,.pdf,.docx,.xlsx,.pptx,.txt,.md,.csv"
export const MAX_FILES = 5
export const MAX_PHOTOS = 3
const MAX_SIDE = 1600

export const isPhoto = (a: { content_type: string }) => a.content_type.startsWith("image/")

/** Phone photos are many megabytes. Shrinking them first saves the person's data and time. */
export async function shrink(file: File): Promise<File> {
  if (!file.type.startsWith("image/")) return file
  let bitmap: ImageBitmap
  try { bitmap = await createImageBitmap(file, { imageOrientation: "from-image" }) }
  catch { throw new Error(`This browser can't open ${file.name}. Save it as a JPG and try again.`) }
  if (Math.max(bitmap.width, bitmap.height) <= MAX_SIDE && file.size < 2_000_000 && /\/(jpeg|png|webp)$/.test(file.type)) {
    bitmap.close()
    return file  // small enough already, and saving it again would only blur text
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement("canvas")
  canvas.width = Math.max(1, Math.round(bitmap.width * scale))
  canvas.height = Math.max(1, Math.round(bitmap.height * scale))
  const context = canvas.getContext("2d")!
  context.fillStyle = "#fff"
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.92))
  if (!blob) throw new Error("That photo could not be prepared. Try another one.")
  return new File([blob], file.name.replace(/\.[^.]*$/, "") + ".jpg", { type: "image/jpeg" })
}

interface Item { key: number; name: string; doc?: Doc; preview?: string }

/** Files being added to the next message. They upload at once, so sending is quick. */
export function useAttachments() {
  const toast = useToast()
  const [items, setItems] = useState<Item[]>([])
  const current = useRef(items)
  current.current = items
  const next = useRef(0)

  const change = (update: (items: Item[]) => Item[]) => {
    current.current = update(current.current)
    setItems(current.current)
  }

  const add = async (files: Iterable<File>) => {
    await Promise.all(Array.from(files).map(async (original) => {
      const photo = original.type.startsWith("image/")
      if (current.current.length >= MAX_FILES) return toast(`You can attach up to ${MAX_FILES} files.`, true)
      if (photo && current.current.filter((i) => i.preview).length >= MAX_PHOTOS) return toast(`You can attach up to ${MAX_PHOTOS} photos.`, true)
      const key = next.current++
      change((all) => [...all, { key, name: original.name, preview: photo ? URL.createObjectURL(original) : undefined }])
      try {
        const form = new FormData()
        form.append("file", await shrink(original))
        const doc = await api.post<Doc>("/api/documents", form)
        if (current.current.some((i) => i.key === key)) change((all) => all.map((i) => (i.key === key ? { ...i, doc } : i)))
        else void api.delete(`/api/documents/${doc.id}`).catch(() => {})  // removed while uploading
      } catch (e) {
        change((all) => all.filter((i) => i.key !== key))
        toast(e instanceof Error && e.name === "Error" ? e.message : errorText(e), true)
      }
    }))
  }
  const remove = (item: Item) => {
    change((all) => all.filter((i) => i.key !== item.key))
    if (item.preview) URL.revokeObjectURL(item.preview)
    if (item.doc) void api.delete(`/api/documents/${item.doc.id}`).catch(() => {})
  }
  /** Hand over the uploaded files and empty the tray. */
  const take = (): Attachment[] => {
    const docs = current.current.flatMap((i) => (i.doc ? [{ id: i.doc.id, filename: i.doc.filename, content_type: i.doc.content_type }] : []))
    current.current.forEach((i) => i.preview && URL.revokeObjectURL(i.preview))
    change(() => [])
    return docs
  }
  return { items, add, remove, take, uploading: items.some((i) => !i.doc) }
}
export type Attachments = ReturnType<typeof useAttachments>

export function AttachButton({ files }: { files: Attachments }) {
  const input = useRef<HTMLInputElement>(null)
  return (
    <>
      <button type="button" className="icon-btn" aria-label="Attach photos or files" onClick={() => input.current?.click()}><Paperclip className="size-5" /></button>
      <input ref={input} type="file" multiple hidden accept={ACCEPT} data-testid="attach" onChange={(e) => {
        void files.add(e.target.files ?? [])
        e.target.value = ""
      }} />
    </>
  )
}

export function AttachmentTray({ files }: { files: Attachments }) {
  if (!files.items.length) return null
  return (
    <ul className="flex flex-wrap gap-2 p-1" aria-label="Attached">
      {files.items.map((i) => (
        <li key={i.key} className="relative">
          {i.preview
            ? <img src={i.preview} alt={i.name} className={`size-16 rounded-md object-cover ${i.doc ? "" : "opacity-50"}`} />
            : <span className="flex h-16 max-w-48 items-center gap-2 rounded-md bg-raised px-3 pr-8 text-sm"><FileText className="size-5 shrink-0" aria-hidden /><span className="line-clamp-2 break-words">{i.name}</span></span>}
          {!i.doc && <Loader2 className="absolute inset-0 m-auto size-6 animate-spin" aria-label={`Uploading ${i.name}`} />}
          <button type="button" aria-label={`Remove ${i.name}`} onClick={() => files.remove(i)}
            className="absolute -right-2 -top-2 grid size-7 place-items-center rounded-full border border-line bg-ground text-ink hover:bg-raised"><X className="size-4" /></button>
        </li>
      ))}
    </ul>
  )
}

/** Paste a screenshot, or drop files anywhere on the area this is spread onto. */
export const dropAndPaste = (files: Attachments) => ({
  onPaste: (e: React.ClipboardEvent) => { if (e.clipboardData.files.length) { e.preventDefault(); void files.add(e.clipboardData.files) } },
  onDragOver: (e: React.DragEvent) => { if (e.dataTransfer.types.includes("Files")) e.preventDefault() },
  onDrop: (e: React.DragEvent) => { if (e.dataTransfer.files.length) { e.preventDefault(); void files.add(e.dataTransfer.files) } },
})

function Photo({ file }: { file: Attachment }) {
  const [url, setUrl] = useState<string | null>()
  const [open, setOpen] = useState(false)
  useEffect(() => {
    let made = "", gone = false
    api.response("GET", `/api/documents/${file.id}/file`).then((r) => r.blob()).then((b) => {
      if (gone) return
      made = URL.createObjectURL(new Blob([b], { type: "image/jpeg" }))
      setUrl(made)
    }).catch(() => { if (!gone) setUrl(null) })
    return () => { gone = true; if (made) URL.revokeObjectURL(made) }
  }, [file.id])
  if (url === null) return <span className="flex items-center gap-2 rounded-md bg-raised px-3 py-2 text-sm text-soft"><ImageOff className="size-4" aria-hidden /> {file.filename} was deleted</span>
  if (!url) return <span className="block size-40 animate-pulse rounded-lg bg-raised" aria-label={`Loading ${file.filename}`} />
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label={`Open ${file.filename}`}><img src={url} alt={file.filename} className="max-h-60 max-w-full rounded-lg object-cover" /></button>
      {open && <Dialog title={file.filename} onClose={() => setOpen(false)}><img src={url} alt={file.filename} className="mx-auto max-h-[70vh] rounded-md" /></Dialog>}
    </>
  )
}

export function MessageFiles({ files }: { files: Attachment[] }) {
  const toast = useToast()
  if (!files.length) return null
  return (
    <div className="ml-auto flex w-fit max-w-[85%] flex-wrap justify-end gap-2">
      {files.map((f) => isPhoto(f) ? <Photo key={f.id} file={f} /> : (
        <button key={f.id} type="button" className="flex min-h-11 items-center gap-2 rounded-md border border-line px-3 text-left hover:bg-raised"
          onClick={() => void api.response("GET", `/api/documents/${f.id}/file`).then((r) => r.blob()).then((b) => saveBlob(b, f.filename)).catch((e) => toast(errorText(e), true))}>
          <FileText className="size-5 shrink-0" aria-hidden /><span className="break-all">{f.filename}</span>
        </button>
      ))}
    </div>
  )
}
