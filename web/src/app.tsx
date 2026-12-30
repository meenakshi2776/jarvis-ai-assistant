import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Api, ApiError } from "@shared/api"
import { Live, type LiveState } from "@shared/live"
import type { Entity, Me } from "@shared/types"

let signedOut = () => {}
export const api = new Api({
  baseUrl: "",
  client: "web",
  store: { read: async () => null, write: async () => {} },
  onSignedOut: () => signedOut(),
})
export const live = new Live(api)

/**
 * The administrator's account is created by the server, which only knows UTC. Adopt the device's
 * timezone the first time, and never again, so that choosing UTC on purpose is respected.
 */
function missingTimezone(me: Me): string | null {
  const key = `timezone-checked-${me.id}`
  try {
    if (localStorage.getItem(key)) return null
    localStorage.setItem(key, "1")
  } catch { return null }
  const device = Intl.DateTimeFormat().resolvedOptions().timeZone
  return me.profile.timezone === "UTC" && device && device !== "UTC" ? device : null
}

interface Session {
  me: Me | null
  loading: boolean
  /** Set when the first load failed because the server could not be reached. */
  offline: boolean
  setMe: (me: Me) => void
  enter: () => Promise<void>
  leave: () => Promise<void>
}
const SessionContext = createContext<Session>(null!)
export const useSession = () => useContext(SessionContext)
/** Only for screens behind sign-in. */
export const useMe = () => useSession().me!

const ToastContext = createContext<(message: string, bad?: boolean) => void>(() => {})
export const useToast = () => useContext(ToastContext)

export function errorText(error: unknown) {
  return error instanceof ApiError || (error instanceof Error && error.name === "Error") ? error.message : "Something went wrong. Try again."
}

export function Providers({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  const [offline, setOffline] = useState(false)
  const [toast, setToast] = useState<{ message: string; bad: boolean } | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)

  const layer = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = layer.current
    if (!el?.showPopover) return
    if (el.matches(":popover-open")) el.hidePopover()
    if (toast) el.showPopover()
  }, [toast])

  const show = useCallback((message: string, bad = false) => {
    clearTimeout(timer.current)
    setToast({ message, bad })
    timer.current = setTimeout(() => setToast(null), bad ? 7000 : 3500)
  }, [])

  const enter = useCallback(async () => {
    let account = await api.get<Me>("/api/me")
    const zone = missingTimezone(account)
    if (zone) account = await api.patch<Me>("/api/me/profile", { timezone: zone }).catch(() => account)
    setMe(account)
    void live.start()
  }, [])

  const drop = useCallback(() => { live.stop(); setMe(null) }, [])

  useEffect(() => {
    signedOut = drop
    void (async () => {
      try { if (await api.refresh()) await enter() }
      catch (e) { setOffline(e instanceof ApiError && (e.offline || e.status >= 500)) }
      finally { setLoading(false) }
    })()
    const wake = () => { if (document.visibilityState === "visible") live.wake() }
    window.addEventListener("online", wake)
    document.addEventListener("visibilitychange", wake)
    const off = live.on((e) => {
      if (e.type === "changed" && e.entities.includes("settings")) void api.get<Me>("/api/me").then(setMe, () => {})
    })
    return () => {
      off()
      window.removeEventListener("online", wake)
      document.removeEventListener("visibilitychange", wake)
    }
  }, [drop, enter])

  useEffect(() => {
    if (me) document.documentElement.dataset.theme = me.profile.theme
  }, [me])

  const session = useMemo<Session>(() => ({
    me, loading, offline, setMe, enter,
    leave: async () => { await api.logout(); drop() },
  }), [me, loading, offline, enter, drop])

  return (
    <SessionContext value={session}>
      <ToastContext value={show}>
        {children}
        {/* A popover sits above open dialogs, where form errors have to be visible. */}
        <div ref={layer} popover="manual" role="status" className="pointer-events-none fixed inset-x-0 bottom-24 top-auto m-0 w-full justify-center border-0 bg-transparent px-4 open:flex md:bottom-8">
          {toast && (
            <div className={`max-w-md rounded-md border bg-raised px-4 py-3 text-ink ${toast.bad ? "border-danger" : "border-line"}`}>
              {toast.message}
            </div>
          )}
        </div>
      </ToastContext>
    </SessionContext>
  )
}

/** Load a resource, and load it again whenever another device or the assistant changes it. */
export function useData<T>(path: string | null, entities: Entity[]) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const latest = useRef(0)
  const key = entities.join()

  const reload = useCallback(async () => {
    if (!path) return
    const turn = ++latest.current
    try {
      const fresh = await api.get<T>(path)
      if (turn === latest.current) { setData(fresh); setError(null) }
    } catch (e) {
      if (turn === latest.current) setError(errorText(e))
    }
  }, [path])

  useEffect(() => {
    void reload()
    let timer: ReturnType<typeof setTimeout>
    const off = live.on((e) => {
      const relevant = e.type === "ready" || (e.type === "changed" && e.entities.some((x) => key.split(",").includes(x)))
      if (relevant) { clearTimeout(timer); timer = setTimeout(() => void reload(), 120) }
    })
    return () => { off(); clearTimeout(timer); latest.current++ }
  }, [reload, key])

  return { data, error, reload, setData }
}

export function useLiveState(): LiveState {
  const [state, setState] = useState(live.state)
  useEffect(() => live.watch(setState), [])
  return state
}

/** Run something the person asked for, and say so if it fails. */
export function useAction() {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const run = useCallback(async (work: () => Promise<unknown>, done?: string) => {
    setBusy(true)
    try { await work(); if (done) toast(done); return true }
    catch (e) { toast(errorText(e), true); return false }
    finally { setBusy(false) }
  }, [toast])
  return { run, busy }
}
