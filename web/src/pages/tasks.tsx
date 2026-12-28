import { useState } from "react"
import { BellRing, Plus, Repeat, Trash2 } from "lucide-react"
import type { Reminder, Task } from "@shared/types"
import { toLocalInput, when } from "@shared/time"
import { api, useAction, useData } from "../app"
import { Confirm, Dialog, Field, LoadState, Page } from "../ui/kit"

function TaskForm({ task, lists, close }: { task?: Task; lists: string[]; close: () => void }) {
  const { run, busy } = useAction()
  return (
    <Dialog title={task ? "Edit task" : "Add task"} onClose={close}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault()
        const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
        const body = { title: f.title, notes: f.notes, list_name: f.list_name.trim() || "Personal", priority: f.priority, due_at: f.due_at ? new Date(f.due_at).toISOString() : null }
        const ok = await run(() => task ? api.patch(`/api/tasks/${task.id}`, { ...body, status: f.status }) : api.post("/api/tasks", body), task ? "Saved" : "Added")
        if (ok) close()
      }}>
        <Field label="Task">{(id) => <input id={id} name="title" className="field" defaultValue={task?.title} maxLength={200} required autoFocus />}</Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Due">{(id) => <input id={id} name="due_at" type="datetime-local" className="field" defaultValue={task?.due_at ? toLocalInput(new Date(task.due_at)) : ""} />}</Field>
          <Field label="Priority">{(id) => <select id={id} name="priority" className="field" defaultValue={task?.priority ?? "normal"}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option></select>}</Field>
          <Field label="List">{(id) => <><input id={id} name="list_name" className="field" list="lists" defaultValue={task?.list_name ?? "Personal"} maxLength={60} /><datalist id="lists">{lists.map((l) => <option key={l} value={l} />)}</datalist></>}</Field>
          {task && <Field label="Status">{(id) => <select id={id} name="status" className="field" defaultValue={task.status}><option value="todo">To do</option><option value="in_progress">In progress</option><option value="done">Done</option></select>}</Field>}
        </div>
        <Field label="Notes">{(id) => <textarea id={id} name="notes" className="field" rows={3} defaultValue={task?.notes} maxLength={5000} />}</Field>
        <button className="btn btn-main w-full" disabled={busy}>{task ? "Save changes" : "Add task"}</button>
      </form>
    </Dialog>
  )
}

function ReminderForm({ reminder, close }: { reminder?: Reminder; close: () => void }) {
  const { run, busy } = useAction()
  const start = reminder ? new Date(reminder.remind_at) : new Date(Date.now() + 3600000)
  return (
    <Dialog title={reminder ? "Edit reminder" : "Add reminder"} onClose={close}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault()
        const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
        const body = { text: f.text, remind_at: new Date(f.remind_at).toISOString(), repeat: f.repeat }
        if (await run(() => reminder ? api.patch(`/api/reminders/${reminder.id}`, body) : api.post("/api/reminders", body), reminder ? "Saved" : "Reminder set")) close()
      }}>
        <Field label="Remind me to">{(id) => <input id={id} name="text" className="field" defaultValue={reminder?.text} maxLength={300} required autoFocus />}</Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="When">{(id) => <input id={id} name="remind_at" type="datetime-local" className="field" defaultValue={toLocalInput(start)} required />}</Field>
          <Field label="Repeat">{(id) => <select id={id} name="repeat" className="field" defaultValue={reminder?.repeat ?? "none"}><option value="none">Never</option><option value="daily">Every day</option><option value="weekly">Every week</option></select>}</Field>
        </div>
        <button className="btn btn-main w-full" disabled={busy}>{reminder ? "Save changes" : "Set reminder"}</button>
      </form>
    </Dialog>
  )
}

export function TasksPage() {
  const tasks = useData<Task[]>("/api/tasks", ["tasks"])
  const reminders = useData<Reminder[]>("/api/reminders", ["reminders"])
  const { run } = useAction()
  const [list, setList] = useState("")
  const [showDone, setShowDone] = useState(false)
  const [editTask, setEditTask] = useState<Task | "new" | null>(null)
  const [editReminder, setEditReminder] = useState<Reminder | "new" | null>(null)
  const [removing, setRemoving] = useState<{ path: string; name: string } | null>(null)

  const lists = [...new Set(tasks.data?.map((t) => t.list_name) ?? [])].sort()
  const inList = tasks.data?.filter((t) => !list || t.list_name === list) ?? []
  const open = inList.filter((t) => t.status !== "done")
  const done = inList.filter((t) => t.status === "done").sort((a, b) => (b.completed_at ?? "").localeCompare(a.completed_at ?? ""))
  const late = (t: Task) => t.status !== "done" && t.due_at && new Date(t.due_at) < new Date()

  const row = (t: Task) => (
    <li key={t.id} className="flex items-start gap-1 py-1">
      <label className="grid size-11 shrink-0 cursor-pointer place-items-center">
        <input type="checkbox" className="size-5 cursor-pointer accent-[var(--signal)]" checked={t.status === "done"} aria-label={`Done: ${t.title}`}
          onChange={() => {
            const status = t.status === "done" ? "todo" : "done"
            tasks.setData((all) => all?.map((x) => (x.id === t.id ? { ...x, status } : x)) ?? null)
            void run(() => api.patch(`/api/tasks/${t.id}`, { status })).then(tasks.reload)
          }} />
      </label>
      <button className="min-h-11 min-w-0 flex-1 py-2 text-left" onClick={() => setEditTask(t)}>
        <span className={`block break-words ${t.status === "done" ? "text-soft line-through" : ""}`}>{t.title}</span>
        <span className="block text-sm text-soft">
          {[t.status === "in_progress" && "In progress", t.priority === "high" && "High priority", !list && t.list_name].filter(Boolean).join(", ")}
          {t.due_at && <span className={`ml-2 ${late(t) ? "text-danger" : ""}`}>{when(t.due_at)}</span>}
        </span>
      </button>
      <button className="icon-btn" aria-label={`Delete ${t.title}`} onClick={() => setRemoving({ path: `/api/tasks/${t.id}`, name: t.title })}><Trash2 className="size-4" /></button>
    </li>
  )

  return (
    <Page title="Tasks and reminders">
      <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[1.3fr_1fr]">
        <section aria-labelledby="tasks">
          <div className="flex items-center justify-between gap-3">
            <h2 id="tasks" className="text-xl">Tasks</h2>
            <button className="btn btn-main" onClick={() => setEditTask("new")}><Plus className="size-4" aria-hidden /> Add task</button>
          </div>
          {lists.length > 1 && (
            <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Lists">
              {["", ...lists].map((l) => <button key={l} aria-pressed={l === list} onClick={() => setList(l)} className={`min-h-9 rounded-md px-3 ${l === list ? "bg-raised font-semibold" : "text-soft hover:text-ink"}`}>{l || "All"}</button>)}
            </div>
          )}
          <LoadState error={tasks.error} retry={tasks.reload} loading={!tasks.data} empty={tasks.data && !open.length ? "No open tasks. Add one here, or tell the assistant what needs doing." : undefined} />
          <ul className="mt-2 divide-y divide-line">{open.map(row)}</ul>
          {done.length > 0 && <button className="btn mt-2 px-0 text-soft underline underline-offset-4" onClick={() => setShowDone(!showDone)}>{showDone ? "Hide finished tasks" : `Show ${done.length} finished`}</button>}
          {showDone && <ul className="divide-y divide-line">{done.map(row)}</ul>}
        </section>
        <section aria-labelledby="reminders">
          <div className="flex items-center justify-between gap-3">
            <h2 id="reminders" className="text-xl">Reminders</h2>
            <button className="btn btn-plain" onClick={() => setEditReminder("new")}><Plus className="size-4" aria-hidden /> Add reminder</button>
          </div>
          <LoadState error={reminders.error} retry={reminders.reload} loading={!reminders.data} empty={reminders.data?.length === 0 ? "No reminders are set." : undefined} />
          <ul className="mt-2 divide-y divide-line">
            {reminders.data?.map((r) => (
              <li key={r.id} className="flex items-start gap-1 py-1">
                <span className="grid size-11 shrink-0 place-items-center text-soft">{r.repeat === "none" ? <BellRing className="size-4" aria-hidden /> : <Repeat className="size-4" aria-label={r.repeat === "daily" ? "Every day" : "Every week"} />}</span>
                <button className="min-h-11 min-w-0 flex-1 py-2 text-left" onClick={() => setEditReminder(r)}>
                  <span className={`block break-words ${r.status === "delivered" ? "text-soft" : ""}`}>{r.text}</span>
                  <span className="block text-sm text-soft">{when(r.remind_at)}{r.status === "delivered" && ", delivered"}</span>
                </button>
                <button className="icon-btn" aria-label={`Delete ${r.text}`} onClick={() => setRemoving({ path: `/api/reminders/${r.id}`, name: r.text })}><Trash2 className="size-4" /></button>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {editTask && <TaskForm task={editTask === "new" ? undefined : editTask} lists={lists} close={() => { setEditTask(null); void tasks.reload() }} />}
      {editReminder && <ReminderForm reminder={editReminder === "new" ? undefined : editReminder} close={() => { setEditReminder(null); void reminders.reload() }} />}
      {removing && <Confirm title="Delete this?" body={`“${removing.name}” will be deleted from all your devices.`} action="Delete" onClose={() => setRemoving(null)}
        onYes={() => void run(() => api.delete(removing.path), "Deleted").then(() => { void tasks.reload(); void reminders.reload() })} />}
    </Page>
  )
}
