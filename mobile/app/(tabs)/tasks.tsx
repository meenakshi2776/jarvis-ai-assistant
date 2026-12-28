import { useState } from "react"
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, View } from "react-native"
import { SafeAreaProvider } from "react-native-safe-area-context"
import { when } from "@shared/time"
import type { Reminder, Task } from "@shared/types"
import { askForNotifications, scheduleOnPhone } from "../../src/reminders"
import { api, attempt, useData, useMe } from "../../src/session"
import { Button, Choice, Field, Icon, IconButton, Load, Row, s, Screen, T } from "../../src/ui"
import { WhenField } from "../../src/when-field"

type Editing = { kind: "task"; item?: Task } | { kind: "reminder"; item?: Reminder }

function Editor({ editing, close }: { editing: Editing; close: () => void }) {
  const task = editing.kind === "task" ? editing.item : undefined
  const reminder = editing.kind === "reminder" ? editing.item : undefined
  const { notifications } = useMe()
  const [text, setText] = useState(task?.title ?? reminder?.text ?? "")
  const [list, setList] = useState(task?.list_name ?? "Personal")
  const [priority, setPriority] = useState(task?.priority ?? "normal")
  const [repeat, setRepeat] = useState(reminder?.repeat ?? "none")
  const start = task?.due_at ?? reminder?.remind_at
  const [at, setAt] = useState<Date | null>(start ? new Date(start) : editing.kind === "reminder" ? new Date(Date.now() + 3600000) : null)
  const [busy, setBusy] = useState(false)

  const save = async () => {
    setBusy(true)
    const ok = await attempt(async () => {
      if (editing.kind === "task") {
        const body = { title: text.trim(), list_name: list.trim() || "Personal", priority, due_at: at?.toISOString() ?? null }
        await (task ? api.patch(`/api/tasks/${task.id}`, body) : api.post("/api/tasks", body))
      } else {
        const body = { text: text.trim(), remind_at: at!.toISOString(), repeat }
        await (reminder ? api.patch(`/api/reminders/${reminder.id}`, body) : api.post("/api/reminders", body))
      }
    })
    setBusy(false)
    if (!ok) return
    close()
    // The first saved time is the moment when notifications make sense to ask about.
    if (at && await askForNotifications()) {
      const [reminders, tasks] = await Promise.all([api.get<Reminder[]>("/api/reminders"), api.get<Task[]>("/api/tasks")]).catch(() => [[], []] as [Reminder[], Task[]])
      if (reminders.length || tasks.length) void scheduleOnPhone(reminders, tasks, notifications)
    }
  }
  return (
    <Modal animationType="slide" onRequestClose={close}>
      <SafeAreaProvider>
        <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : "height"}>
          <Screen title={`${editing.item ? "Edit" : "Add"} ${editing.kind}`} action={<IconButton name="close" label="Close" onPress={close} />}>
            <Field label={editing.kind === "task" ? "Task" : "Remind me to"} value={text} onChangeText={setText} maxLength={editing.kind === "task" ? 200 : 300} autoFocus={!editing.item} />
            <WhenField label={editing.kind === "task" ? "Due" : "When"} value={at} onChange={setAt} optional={editing.kind === "task"} />
            {editing.kind === "task" ? <>
              <Choice label="Priority" value={priority} onChange={setPriority} options={{ low: "Low", normal: "Normal", high: "High" }} />
              <Field label="List" value={list} onChangeText={setList} maxLength={60} />
            </> : <Choice label="Repeat" value={repeat} onChange={setRepeat} options={{ none: "Never", daily: "Every day", weekly: "Every week" }} />}
            <Button label={editing.item ? "Save changes" : editing.kind === "task" ? "Add task" : "Set reminder"} busy={busy} disabled={!text.trim() || (editing.kind === "reminder" && !at)} onPress={() => void save()} />
          </Screen>
        </KeyboardAvoidingView>
      </SafeAreaProvider>
    </Modal>
  )
}

export default function Tasks() {
  const tasks = useData<Task[]>("/api/tasks", ["tasks"])
  const reminders = useData<Reminder[]>("/api/reminders", ["reminders"])
  const [editing, setEditing] = useState<Editing | null>(null)
  const [done, setDone] = useState(false)
  const shown = tasks.data?.filter((t) => done || t.status !== "done") ?? null
  const finished = tasks.data?.filter((t) => t.status === "done").length ?? 0
  const remove = (path: string, name: string, reload: () => void) => Alert.alert("Delete this?", `“${name}” will be deleted from all your devices.`, [
    { text: "Cancel", style: "cancel" },
    { text: "Delete", style: "destructive", onPress: () => void attempt(() => api.delete(path)).then(reload) },
  ])
  return (
    <Screen title="Tasks and reminders">
      <View>
        <View style={s.head}><T size={20} weight="strong" accessibilityRole="header" style={s.grow}>Tasks</T><Button label="Add task" icon="add" onPress={() => setEditing({ kind: "task" })} /></View>
        <Load data={shown} error={tasks.error} retry={tasks.reload} empty="No open tasks. Add one here, or tell the assistant what needs doing." />
        {shown?.map((t) => (
          <Row key={t.id}>
            <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: t.status === "done" }} accessibilityLabel={`Done: ${t.title}`} style={s.icon}
              onPress={() => void attempt(() => api.patch(`/api/tasks/${t.id}`, { status: t.status === "done" ? "todo" : "done" })).then(tasks.reload)}>
              <Icon name={t.status === "done" ? "checkbox" : "square-outline"} tone={t.status === "done" ? "signal" : "soft"} />
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityHint="Edits this task" style={s.grow} onPress={() => setEditing({ kind: "task", item: t })}>
              <T tone={t.status === "done" ? "soft" : "ink"} style={t.status === "done" && { textDecorationLine: "line-through" }}>{t.title}</T>
              <T size={14} tone={t.due_at && t.status !== "done" && new Date(t.due_at) < new Date() ? "danger" : "soft"}>{[t.priority === "high" && "High priority", t.list_name, t.due_at && when(t.due_at)].filter(Boolean).join(", ")}</T>
            </Pressable>
            <IconButton name="trash-outline" size={18} label={`Delete ${t.title}`} onPress={() => remove(`/api/tasks/${t.id}`, t.title, tasks.reload)} />
          </Row>
        ))}
        {finished > 0 && <Button kind="plain" style={{ marginTop: 12 }} label={done ? "Hide finished tasks" : `Show ${finished} finished`} onPress={() => setDone(!done)} />}
      </View>
      <View>
        <View style={s.head}><T size={20} weight="strong" accessibilityRole="header" style={s.grow}>Reminders</T><Button kind="plain" label="Add reminder" icon="add" onPress={() => setEditing({ kind: "reminder" })} /></View>
        <Load data={reminders.data} error={reminders.error} retry={reminders.reload} empty="No reminders are set." />
        {reminders.data?.map((r) => (
          <Row key={r.id}>
            <Pressable accessibilityRole="button" accessibilityHint="Edits this reminder" style={s.grow} onPress={() => setEditing({ kind: "reminder", item: r })}>
              <T tone={r.status === "delivered" ? "soft" : "ink"}>{r.text}</T>
              <T size={14} tone="soft">{when(r.remind_at)}{{ none: "", daily: ", every day", weekly: ", every week" }[r.repeat]}{r.status === "delivered" && ", delivered"}</T>
            </Pressable>
            <IconButton name="trash-outline" size={18} label={`Delete ${r.text}`} onPress={() => remove(`/api/reminders/${r.id}`, r.text, reminders.reload)} />
          </Row>
        ))}
      </View>
      {editing && <Editor editing={editing} close={() => { setEditing(null); void tasks.reload(); void reminders.reload() }} />}
    </Screen>
  )
}
