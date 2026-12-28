import { useState } from "react"
import { NavLink, useParams } from "react-router"
import { when } from "@shared/time"
import { api, useAction, useData, useMe } from "../app"
import { Field, LoadState, Page, Toggle } from "../ui/kit"

interface Stats {
  users: number; active_7d: number; new_7d: number; documents: number; storage_bytes: number
  input_tokens_30d: number; output_tokens_30d: number
  days: { day: string; messages: number; users: number }[]
  tools: { tool: string; status: string; count: number }[]
}
interface AdminUser { id: string; email: string; display_name: string; role: string; is_active: boolean; email_verified: boolean; daily_message_limit: number | null; created_at: string; last_seen_at: string | null; messages_30d: number }

function Usage() {
  const { data, error, reload } = useData<Stats>("/api/admin/stats", [])
  const [focus, setFocus] = useState<number | null>(null)
  if (!data) return <LoadState error={error} retry={reload} loading />
  const peak = Math.max(1, ...data.days.map((d) => d.messages))
  const total = data.days.reduce((n, d) => n + d.messages, 0)
  const shown = focus === null ? null : data.days[focus]
  const tools = Object.entries(data.tools.reduce<Record<string, { ok: number; failed: number }>>((all, t) => {
    const row = (all[t.tool] ??= { ok: 0, failed: 0 })
    if (t.status === "succeeded") row.ok += t.count
    if (t.status === "failed") row.failed += t.count
    return all
  }, {})).sort((a, b) => b[1].ok - a[1].ok)
  const date = (d: string) => new Date(d + "T00:00").toLocaleDateString([], { day: "numeric", month: "short" })
  return (
    <>
      <p className="max-w-prose text-lg">{data.users} {data.users === 1 ? "account" : "accounts"}, {data.active_7d} used in the last 7 days and {data.new_7d} new. {data.documents} files take up {(data.storage_bytes / 1048576).toFixed(1)} MB.</p>
      <h2 className="mt-8 text-xl">Messages per day</h2>
      <p className="text-soft">{shown ? `${date(shown.day)}: ${shown.messages} messages from ${shown.users} ${shown.users === 1 ? "person" : "people"}` : `${total} in the last 30 days`}</p>
      <div className="mt-3 flex h-40 items-end gap-0.5 border-b border-line" onMouseLeave={() => setFocus(null)} role="img" aria-label={`Messages per day for 30 days. ${total} in total, at most ${peak} in one day.`}>
        {data.days.map((d, i) => (
          <div key={d.day} className="flex h-full flex-1 items-end" onMouseEnter={() => setFocus(i)}>
            <div className={`w-full rounded-t-sm ${focus === i ? "bg-ink" : "bg-signal"}`} style={{ height: d.messages ? `max(3px, ${(d.messages / peak) * 100}%)` : 0 }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-sm text-soft"><span>{date(data.days[0].day)}</span><span>{date(data.days[29].day)}</span></div>
      <p className="mt-6 text-soft">AI usage in 30 days: {data.input_tokens_30d.toLocaleString()} tokens read and {data.output_tokens_30d.toLocaleString()} written.</p>
      {tools.length > 0 && (
        <table className="mt-6 w-full max-w-lg text-left">
          <caption className="mb-2 text-left font-display text-xl font-semibold">Tools used in 30 days</caption>
          <thead className="text-sm text-soft"><tr><th className="py-1 font-normal">Tool</th><th className="text-right font-normal">Succeeded</th><th className="text-right font-normal">Failed</th></tr></thead>
          <tbody className="tabular-nums">{tools.map(([name, n]) => <tr key={name} className="border-t border-line"><td className="py-1.5">{name.replaceAll("_", " ")}</td><td className="text-right">{n.ok}</td><td className="text-right">{n.failed}</td></tr>)}</tbody>
        </table>
      )}
    </>
  )
}

function Accounts() {
  const me = useMe()
  const [q, setQ] = useState("")
  const { data, error, reload } = useData<AdminUser[]>(`/api/admin/users?q=${encodeURIComponent(q)}`, [])
  const { run, busy } = useAction()
  const change = (u: AdminUser, body: Record<string, unknown>, done: string) => void run(() => api.patch(`/api/admin/users/${u.id}`, body), done).then(reload)
  return (
    <>
      <input type="search" className="field max-w-sm" placeholder="Search by email" aria-label="Search by email" value={q} onChange={(e) => setQ(e.target.value)} />
      <LoadState error={error} retry={reload} loading={!data} empty={data?.length === 0 ? "No account matches." : undefined} />
      <ul className="mt-3 divide-y divide-line">
        {data?.map((u) => (
          <li key={u.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
            <div className="min-w-60 flex-1">
              <p className="break-all font-semibold">{u.email}{!u.is_active && <span className="ml-2 font-normal text-danger">Disabled</span>}</p>
              <p className="text-sm text-soft">{u.display_name}{u.role === "admin" && ", administrator"}. {u.messages_30d} messages in 30 days. {u.last_seen_at ? `Last seen ${when(u.last_seen_at)}.` : ""}</p>
            </div>
            <form className="flex items-center gap-2" onSubmit={(e) => {
              e.preventDefault()
              const v = String(new FormData(e.currentTarget).get("limit"))
              change(u, { daily_message_limit: v === "" ? null : Number(v) }, "Limit saved")
            }}>
              <input name="limit" type="number" min={0} max={100000} defaultValue={u.daily_message_limit ?? ""} placeholder="Default" aria-label={`Daily messages for ${u.email}`} className="field w-28" />
              <button className="btn btn-plain" disabled={busy}>Set limit</button>
            </form>
            {u.id !== me.id && <button className={`btn ${u.is_active ? "btn-danger" : "btn-plain"}`} disabled={busy} onClick={() => change(u, { is_active: !u.is_active }, u.is_active ? "Account disabled" : "Account enabled")}>{u.is_active ? "Disable" : "Enable"}</button>}
          </li>
        ))}
      </ul>
    </>
  )
}

interface AppSettings { registration_open: boolean; daily_message_limit: number | null; announcement: string; default_daily_limit: number }

function Service() {
  const health = useData<Record<string, { ok: boolean; detail: string }>>("/api/admin/health", [])
  const settings = useData<AppSettings>("/api/admin/settings", [])
  const { run, busy } = useAction()
  const save = (body: Record<string, unknown>) => void run(() => api.patch("/api/admin/settings", body), "Saved").then(settings.reload)
  const s = settings.data
  return (
    <>
      <h2 className="text-xl">Health</h2>
      <LoadState error={health.error} retry={health.reload} loading={!health.data} />
      <dl className="mt-2 divide-y divide-line">
        {health.data && Object.entries(health.data).map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4 py-2"><dt className="capitalize">{k.replaceAll("_", " ")}</dt><dd className={v.ok ? "text-good" : "text-soft"}>{v.detail}</dd></div>
        ))}
      </dl>
      <h2 className="mt-8 text-xl">Global settings</h2>
      <LoadState error={settings.error} retry={settings.reload} loading={!s} />
      {s && <>
        <Toggle label="Allow new registrations" checked={s.registration_open} onChange={(registration_open) => save({ registration_open })} />
        <form key={JSON.stringify(s)} className="mt-3 space-y-4" onSubmit={(e) => {
          e.preventDefault()
          const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
          save({ daily_message_limit: f.limit === "" ? null : Number(f.limit), announcement: f.announcement })
        }}>
          <Field label="Messages per person per day" hint={`Leave empty for the server's default of ${s.default_daily_limit}.`}>{(id) => <input id={id} name="limit" type="number" min={0} max={100000} className="field max-w-40" defaultValue={s.daily_message_limit ?? ""} />}</Field>
          <Field label="Announcement" hint="Shown on the sign-in page and sent to everyone who accepts announcements.">{(id) => <input id={id} name="announcement" className="field" maxLength={300} defaultValue={s.announcement} />}</Field>
          <button className="btn btn-main" disabled={busy}>Save changes</button>
        </form>
      </>}
    </>
  )
}

interface ErrorRow { id: string; request_id: string; source: string; kind: string; location: string; created_at: string }
interface AuditRow { id: string; email: string | null; action: string; detail: string; created_at: string }

function Logs() {
  const errors = useData<ErrorRow[]>("/api/admin/errors", [])
  const audit = useData<AuditRow[]>("/api/admin/audit", [])
  return (
    <>
      <h2 className="text-xl">Errors</h2>
      <LoadState error={errors.error} retry={errors.reload} loading={!errors.data} empty={errors.data?.length === 0 ? "No errors have been recorded." : undefined} />
      <ul className="divide-y divide-line">{errors.data?.map((e) => <li key={e.id} className="py-2"><p>{e.kind} in {e.source}</p><p className="break-all text-sm text-soft">{e.location}, {when(e.created_at)}, request {e.request_id}</p></li>)}</ul>
      <h2 className="mt-8 text-xl">Sensitive actions</h2>
      <LoadState error={audit.error} retry={audit.reload} loading={!audit.data} empty={audit.data?.length === 0 ? "Nothing has been recorded." : undefined} />
      <ul className="divide-y divide-line">{audit.data?.map((a) => <li key={a.id} className="flex flex-wrap justify-between gap-x-4 py-2"><span className="break-all">{a.action.replace(".", ": ").replaceAll("_", " ")}{a.detail && ` (${a.detail})`}</span><span className="text-sm text-soft">{a.email ?? "Deleted account"}, {when(a.created_at)}</span></li>)}</ul>
    </>
  )
}

const TABS = { usage: ["Usage", Usage], accounts: ["Accounts", Accounts], service: ["Service", Service], logs: ["Logs", Logs] } as const

export function AdminPage() {
  const { tab = "usage" } = useParams()
  const [title, Tab] = TABS[tab as keyof typeof TABS] ?? TABS.usage
  return (
    <Page title="Administration" intro="Conversations, memories and files are private and are not shown here.">
      <nav aria-label="Administration" className="mb-6 flex gap-1 overflow-x-auto">
        {Object.entries(TABS).map(([k, [label]]) => <NavLink key={k} to={`/admin/${k}`} className={`flex min-h-11 items-center rounded-md px-4 ${label === title ? "bg-raised font-semibold" : "text-soft hover:text-ink"}`}>{label}</NavLink>)}
      </nav>
      <Tab />
    </Page>
  )
}
