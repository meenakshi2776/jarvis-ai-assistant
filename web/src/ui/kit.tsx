import { useEffect, useId, useRef, type ReactNode } from "react"
import { X } from "lucide-react"

export function Page({ title, intro, action, children }: { title: string; intro?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-6 md:px-8 md:py-10">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl">{title}</h1>
          {intro && <p className="mt-1.5 max-w-prose text-soft">{intro}</p>}
        </div>
        {action}
      </header>
      {children}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1 block font-semibold">{label}</label>
      {children(id)}
      {hint && <p className="mt-1 text-sm text-soft">{hint}</p>}
    </div>
  )
}

export function Toggle({ label, hint, checked, onChange, disabled }: {
  label: string; hint?: string; checked: boolean; onChange: (value: boolean) => void; disabled?: boolean
}) {
  return (
    <label className="flex min-h-11 cursor-pointer items-start justify-between gap-6 py-2">
      <span>
        <span className="font-semibold">{label}</span>
        {hint && <span className="block text-sm text-soft">{hint}</span>}
      </span>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)}
        className="relative mt-0.5 h-7 w-12 shrink-0 cursor-pointer appearance-none rounded-full border border-soft bg-ground transition-colors before:absolute before:left-1 before:top-1 before:size-4.5 before:rounded-full before:bg-soft before:transition-transform checked:border-signal checked:bg-signal checked:before:translate-x-5 checked:before:bg-[#1b1403] disabled:opacity-50" />
    </label>
  )
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { const d = ref.current; d?.showModal?.(); return () => d?.close?.() }, [])
  return (
    <dialog ref={ref} onCancel={onClose} aria-label={title}
      onClick={(e) => { if (e.target === ref.current) onClose() }}
      className="m-auto w-[min(32rem,calc(100vw-2rem))] rounded-lg border border-line bg-panel p-0 text-ink backdrop:bg-black/60">
      <div className="p-5">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-xl">{title}</h2>
          <button className="icon-btn -mr-2" onClick={onClose} aria-label="Close"><X className="size-5" /></button>
        </div>
        {children}
      </div>
    </dialog>
  )
}

export function Confirm({ title, body, action, onYes, onClose }: {
  title: string; body: string; action: string; onYes: () => void; onClose: () => void
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <p className="mb-5 text-soft">{body}</p>
      <div className="flex justify-end gap-3">
        <button className="btn btn-plain" onClick={onClose}>Cancel</button>
        <button className="btn btn-danger" onClick={() => { onYes(); onClose() }}>{action}</button>
      </div>
    </Dialog>
  )
}

export function LoadState({ error, retry, empty, loading }: { error: string | null; retry: () => void; empty?: string; loading: boolean }) {
  if (error && loading) return (
    <div role="alert" className="py-6">
      <p className="text-danger">{error}</p>
      <button className="btn btn-plain mt-3" onClick={retry}>Try again</button>
    </div>
  )
  if (loading) return <p className="py-6 text-soft">Loading</p>
  return empty ? <p className="max-w-prose py-6 text-soft">{empty}</p> : null
}
