import * as SecureStore from "expo-secure-store"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Alert, AppState } from "react-native"
import { Api, ApiError } from "@shared/api"
import { Live, type LiveState } from "@shared/live"
import type { Entity, Me } from "@shared/types"

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? "").replace(/\/$/, "")
const KEY = "jarvis.refresh"

let signedOut = () => {}
export const api = new Api({
  baseUrl: API_URL,
  client: "mobile",
  store: {
    // Kept in the Android Keystore or the iOS Keychain.
    read: () => SecureStore.getItemAsync(KEY),
    write: (token) => (token
      ? SecureStore.setItemAsync(KEY, token, { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY })
      : SecureStore.deleteItemAsync(KEY)),
  },
  onSignedOut: () => signedOut(),
})
export const live = new Live(api)

interface Session {
  me: Me | null
  status: "loading" | "in" | "out" | "unreachable"
  setMe: (me: Me) => void
  enter: () => Promise<void>
  retry: () => void
  leave: () => Promise<void>
}
const Context = createContext<Session>(null!)
export const useSession = () => useContext(Context)
export const useMe = () => useSession().me!

export const errorText = (e: unknown) => (e instanceof Error && e.message ? e.message : "Something went wrong. Try again.")

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [status, setStatus] = useState<Session["status"]>("loading")

  const enter = useCallback(async () => {
    setMe(await api.get<Me>("/api/me"))
    setStatus("in")
    void live.start()
  }, [])
  const drop = useCallback(() => { live.stop(); setMe(null); setStatus("out") }, [])
  const open = useCallback(async () => {
    setStatus("loading")
    try { if (await api.refresh()) await enter(); else setStatus("out") }
    catch (e) { setStatus(e instanceof ApiError && e.status === 401 ? "out" : "unreachable") }
  }, [enter])

  useEffect(() => {
    signedOut = drop
    void open()
    const state = AppState.addEventListener("change", (s) => { if (s === "active") live.wake() })
    const off = live.on((e) => {
      if (e.type === "changed" && e.entities.includes("settings")) void api.get<Me>("/api/me").then(setMe, () => {})
    })
    return () => { state.remove(); off() }
  }, [drop, open])

  const value = useMemo<Session>(() => ({
    me, status, setMe, enter, retry: () => void open(),
    leave: async () => { await api.logout(); drop() },
  }), [me, status, enter, open, drop])
  return <Context value={value}>{children}</Context>
}

export function useLiveState(): LiveState {
  const [state, setState] = useState(live.state)
  useEffect(() => live.watch(setState), [])
  return state
}

/** Load a resource, and load it again whenever another device or the assistant changes it. */
export function useData<T>(path: string, entities: Entity[]) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const turn = useRef(0)
  const key = entities.join()
  const reload = useCallback(async () => {
    const mine = ++turn.current
    try {
      const fresh = await api.get<T>(path)
      if (mine === turn.current) { setData(fresh); setError(null) }
    } catch (e) { if (mine === turn.current) setError(errorText(e)) }
  }, [path])
  useEffect(() => {
    void reload()
    const off = live.on((e) => {
      if (e.type === "ready" || (e.type === "changed" && e.entities.some((x) => key.split(",").includes(x)))) void reload()
    })
    return () => { off(); turn.current++ }
  }, [reload, key])
  return { data, error, reload }
}

/** Do something the person asked for, and say so if it fails. */
export async function attempt(work: () => Promise<unknown>): Promise<boolean> {
  try { await work(); return true }
  catch (e) { Alert.alert("That didn't work", errorText(e)); return false }
}
