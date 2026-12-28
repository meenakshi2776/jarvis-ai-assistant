import { useState } from "react"
import { NavLink, Outlet } from "react-router"
import { Bell, FileText, Home, ListTodo, MessageCircle, Settings, ShieldCheck, WifiOff } from "lucide-react"
import type { Notification } from "@shared/types"
import { when } from "@shared/time"
import { api, useAction, useData, useLiveState, useMe } from "../app"
import { Dialog } from "./kit"

const LINKS = [
  { to: "/", label: "Home", icon: Home },
  { to: "/chat", label: "Chat", icon: MessageCircle },
  { to: "/tasks", label: "Tasks", icon: ListTodo },
  { to: "/documents", label: "Files", icon: FileText },
  { to: "/settings", label: "Settings", icon: Settings },
]

export function Mark({ className = "size-8" }: { className?: string }) {
  return <img src="/icon.svg" alt="" className={className} />
}

function Notifications({ items, close }: { items: Notification[]; close: () => void }) {
  return (
    <Dialog title="Notifications" onClose={close}>
      {items.length === 0 && <p className="text-soft">Reminders and alerts will appear here when they are due.</p>}
      <ul className="max-h-[60vh] divide-y divide-line overflow-y-auto">
        {items.map((n) => (
          <li key={n.id} className="py-3">
            <p className="font-semibold">{n.title}</p>
            {n.body && <p className="whitespace-pre-line text-soft">{n.body}</p>}
            <p className="text-sm text-soft">{when(n.created_at)}</p>
          </li>
        ))}
      </ul>
    </Dialog>
  )
}

export function Shell() {
  const me = useMe()
  const state = useLiveState()
  const { run } = useAction()
  const { data: notifications } = useData<Notification[]>("/api/notifications", ["notifications"])
  const [open, setOpen] = useState(false)
  const unread = notifications?.filter((n) => !n.read).length ?? 0
  const links = me.role === "admin" ? [...LINKS, { to: "/admin", label: "Admin", icon: ShieldCheck }] : LINKS

  const bell = (
    <button className="icon-btn relative" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
      onClick={() => { setOpen(true); if (unread) void run(() => api.post("/api/notifications/read")) }}>
      <Bell className="size-5" />
      {unread > 0 && <span className="absolute right-1 top-1 grid h-4.5 min-w-4.5 place-items-center rounded-full bg-signal px-1 text-xs font-bold text-[#1b1403]">{unread > 9 ? "9+" : unread}</span>}
    </button>
  )
  const link = ({ isActive }: { isActive: boolean }) =>
    `flex min-h-12 items-center gap-3 rounded-md px-3 max-md:min-w-0 max-md:flex-1 max-md:flex-col max-md:justify-center max-md:gap-0.5 max-md:px-0.5 max-md:text-xs ${isActive ? "bg-raised font-semibold text-ink" : "text-soft hover:text-ink"}`

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-signal focus:p-3 focus:text-black">Skip to content</a>
      <aside className="flex shrink-0 items-center justify-between border-line px-4 max-md:h-14 max-md:border-b md:w-56 md:flex-col md:items-stretch md:justify-start md:gap-6 md:border-r md:p-4">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-2.5 font-display text-xl font-semibold"><Mark /> {me.assistant.name}</span>
          <span className="max-md:hidden">{bell}</span>
        </div>
        <nav aria-label="Main" className="flex gap-1 max-md:fixed max-md:inset-x-0 max-md:bottom-0 max-md:z-30 max-md:border-t max-md:border-line max-md:bg-panel max-md:p-1.5 max-md:pb-[max(.375rem,env(safe-area-inset-bottom))] md:flex-col">
          {links.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} className={link}><Icon className="size-5 shrink-0" aria-hidden />{label}</NavLink>
          ))}
        </nav>
        <span className="md:hidden">{bell}</span>
      </aside>
      <main id="main" className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto max-md:pb-19">
        {state === "offline" && (
          <p role="status" className="flex items-center gap-2 bg-raised px-4 py-2 text-sm"><WifiOff className="size-4 shrink-0" aria-hidden /> Reconnecting. What you see may be out of date.</p>
        )}
        <Outlet />
      </main>
      {open && <Notifications items={notifications ?? []} close={() => setOpen(false)} />}
    </div>
  )
}
