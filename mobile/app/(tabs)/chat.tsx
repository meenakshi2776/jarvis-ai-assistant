import * as Clipboard from "expo-clipboard"
import { useLocalSearchParams } from "expo-router"
import { useCallback, useEffect, useReducer, useRef, useState } from "react"
import { ActivityIndicator, Alert, FlatList, KeyboardAvoidingView, Modal, Platform, Pressable, TextInput, View } from "react-native"
import { SafeAreaProvider } from "react-native-safe-area-context"
import { chatReducer, emptyChat, progressText } from "@shared/chat"
import { when } from "@shared/time"
import type { Attachment, Conversation, ConversationDetail, Message, ToolExecution } from "@shared/types"
import { MessageFiles, Tray, useAttachments } from "../../src/attach"
import { Markdown } from "../../src/markdown"
import { api, attempt, errorText, live, useData, useLiveState, useMe } from "../../src/session"
import { Button, Field, Icon, IconButton, Load, Row, s, Screen, T, useTheme } from "../../src/ui"
import { useTalk, useVoice } from "../../src/voice"

const WORD = { running: "Working", succeeded: "Done", failed: "Failed", needs_confirmation: "Needs your approval", declined: "Declined" }

export function ToolCard({ tool, onChange }: { tool: ToolExecution; onChange: (tool: ToolExecution) => void }) {
  const theme = useTheme()
  const [busy, setBusy] = useState(false)
  const waiting = tool.status === "needs_confirmation"
  const decide = async (approve: boolean) => {
    setBusy(true)
    await attempt(async () => onChange(await api.post<ToolExecution>(`/api/activity/${tool.id}/decision`, { approve })))
    setBusy(false)
  }
  return (
    <View style={{ borderWidth: 1, borderColor: waiting ? theme.signal : theme.line, borderRadius: 8, padding: 12, gap: 8 }}>
      <View style={{ flexDirection: "row", gap: 8 }}><T style={s.grow}>{tool.label}</T><T size={14} tone={tool.status === "failed" ? "danger" : tool.status === "succeeded" ? "good" : "soft"}>{WORD[tool.status]}</T></View>
      {tool.status === "failed" && <T size={14} tone="danger">{tool.result}</T>}
      {waiting && Object.entries(tool.arguments).filter(([k, v]) => v !== "" && k !== "id").map(([k, v]) => <T key={k} size={14}><T size={14} tone="soft">{k.replaceAll("_", " ")}: </T>{String(v)}</T>)}
      {waiting && <View style={s.wrap}><Button label="Approve" busy={busy} onPress={() => void decide(true)} /><Button kind="plain" label="Decline" disabled={busy} onPress={() => void decide(false)} /></View>}
    </View>
  )
}

function History({ close, open }: { close: () => void; open: (id: string) => void }) {
  const [q, setQ] = useState("")
  const { data, error, reload } = useData<Conversation[]>(`/api/conversations?limit=100&q=${encodeURIComponent(q.trim())}`, ["conversations"])
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const theme = useTheme()
  return (
    <Modal animationType="slide" onRequestClose={close}>
      <SafeAreaProvider>
        <Screen title="Conversations" action={<IconButton name="close" label="Close" onPress={close} />}>
          {renaming ? (
            <View style={{ gap: 12, padding: 12, borderRadius: 8, backgroundColor: theme.panel }}>
              <Field label="New name" value={renaming.title} maxLength={120} onChangeText={(title) => setRenaming({ ...renaming, title })} autoFocus />
              <Button label="Rename" disabled={!renaming.title.trim()} onPress={() => void attempt(() => api.patch(`/api/conversations/${renaming.id}`, { title: renaming.title.trim() })).then((ok) => { if (ok) { setRenaming(null); void reload() } })} />
              <Button kind="plain" label="Cancel" onPress={() => setRenaming(null)} />
            </View>
          ) : <Field label="Search" value={q} onChangeText={setQ} autoCorrect={false} />}
          <Load data={data} error={error} retry={reload} empty={q ? "Nothing matches that search." : "No conversations yet."} />
          {data?.map((c) => (
            <Row key={c.id}>
              <Pressable style={s.grow} accessibilityRole="button" onPress={() => { open(c.id); close() }}><T numberOfLines={1}>{c.title}</T><T size={14} tone="soft" numberOfLines={1}>{c.snippet || when(c.updated_at)}</T></Pressable>
              <IconButton name="pencil-outline" size={18} label={`Rename ${c.title}`} onPress={() => setRenaming({ id: c.id, title: c.title })} />
              <IconButton name="trash-outline" size={18} label={`Delete ${c.title}`} onPress={() => Alert.alert("Delete conversation?", "It will be deleted from all your devices.", [
                { text: "Cancel", style: "cancel" },
                { text: "Delete", style: "destructive", onPress: () => void attempt(() => api.delete(`/api/conversations/${c.id}`)).then(reload) },
              ])} />
            </Row>
          ))}
        </Screen>
      </SafeAreaProvider>
    </Modal>
  )
}

export default function Chat() {
  const me = useMe()
  const theme = useTheme()
  const params = useLocalSearchParams<{ ask?: string; spoken?: string; open?: string; nonce?: string; attach?: string }>()
  const connection = useLiveState()
  const [chat, dispatch] = useReducer(chatReducer, emptyChat)
  const [text, setText] = useState("")
  const [history, setHistory] = useState(false)
  const [loading, setLoading] = useState(false)
  const current = useRef(chat)
  current.current = chat
  const spoken = useRef(false)

  const files = useAttachments()
  const tray = useRef(files)
  tray.current = files

  const send = useCallback((message: string, bySpeech = false, given?: Attachment[]) => {
    message = message.trim()
    const attachments = given ?? tray.current.ready
    if ((!message && !attachments.length) || current.current.draft) return
    if (!given && tray.current.uploading) {
      setText(message)
      return Alert.alert("Still uploading", "Wait for the upload to finish, then send again.")
    }
    if (!live.send({ type: "chat", text: message, conversation_id: current.current.conversationId, attachments: attachments.map((a) => a.id) })) {
      setText(message)
      return Alert.alert("Not connected yet", "Your message is kept. Send it again in a moment.")
    }
    spoken.current = bySpeech
    setText("")
    if (!given) tray.current.clear()
    dispatch({ type: "send", text: message, attachments })
  }, [])
  const voice = useVoice(me.assistant, (heard) => send(heard, true))
  const talk = useTalk(voice)
  const speak = useRef(voice.speak)
  speak.current = voice.speak
  const speakReplies = useRef(false)
  speakReplies.current = me.assistant.speak_replies

  useEffect(() => live.on((event) => {
    if (!event.type.startsWith("chat.")) return
    const active = current.current.draft
    dispatch(event)
    if (active && event.type === "chat.done" && (spoken.current || speakReplies.current)) speak.current(event.message.content)
  }), [])
  useEffect(() => { if (connection === "offline") dispatch({ type: "lost" }) }, [connection])

  const open = useCallback(async (id: string) => {
    setLoading(true)
    try { dispatch({ type: "load", id, messages: (await api.get<ConversationDetail>(`/api/conversations/${id}`)).messages }) }
    catch (e) { Alert.alert("Couldn't open it", errorText(e)) }
    finally { setLoading(false) }
  }, [])

  // Requests from the home and files screens. The nonce makes the same question count twice.
  const handled = useRef("")
  useEffect(() => {
    if (!params.nonce || handled.current === params.nonce) return
    if (params.open) { handled.current = params.nonce; void open(params.open) }
    else if (params.ask && connection === "online") {
      handled.current = params.nonce
      dispatch({ type: "reset" })
      current.current = emptyChat
      send(params.ask, params.spoken === "1", params.attach ? [JSON.parse(params.attach) as Attachment] : [])
    }
  }, [params.nonce, params.ask, params.open, params.spoken, params.attach, connection, open, send])

  const draft = chat.draft
  const rows: Message[] = draft
    ? [...chat.messages, { id: "draft", conversation_id: "", role: "assistant", content: draft.text, status: "complete", created_at: "", attachments: [], tools: draft.tools }]
    : chat.messages

  const render = ({ item }: { item: Message }) => item.role === "user" ? (
    <View style={{ alignSelf: "flex-end", alignItems: "flex-end", maxWidth: "85%", gap: 8 }}>
      <MessageFiles files={item.attachments} />
      {!!item.content && <View style={{ backgroundColor: theme.raised, borderRadius: 12, borderBottomRightRadius: 3, paddingHorizontal: 14, paddingVertical: 10 }}><T selectable>{item.content}</T></View>}
    </View>
  ) : (
    <View style={{ gap: 8 }}>
      {item.tools.map((t) => <ToolCard key={t.id} tool={t} onChange={(tool) => dispatch(draft ? { type: "chat.tool", tool } : { type: "tool", tool })} />)}
      {!!item.content && <Markdown text={item.content} />}
      {item.id === "draft" && draft?.thinking && <View style={{ flexDirection: "row", gap: 8 }}><ActivityIndicator color={theme.soft} /><T tone="soft">{progressText(draft)}</T></View>}
      {item.status === "interrupted" && <T size={14} tone="soft">Stopped before the end.</T>}
      {!!item.content && item.id !== "draft" && (
        <View style={{ flexDirection: "row", marginLeft: -14, marginTop: -8 }}>
          <IconButton size={18} name="copy-outline" label="Copy answer" onPress={() => void Clipboard.setStringAsync(item.content)} />
          <IconButton size={18} name="volume-medium-outline" label="Read aloud" onPress={() => voice.speak(item.content)} />
        </View>
      )}
    </View>
  )

  return (
    <Screen scroll={false} title={chat.messages.length ? me.assistant.name : "What can I do for you?"}
      action={<View style={{ flexDirection: "row" }}><IconButton name="time-outline" label="Conversations" onPress={() => setHistory(true)} /><IconButton name="add" label="New conversation" onPress={() => dispatch({ type: "reset" })} /></View>}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : "height"}>
        {loading ? <ActivityIndicator style={{ flex: 1 }} /> : (
          <FlatList inverted={rows.length > 0} data={[...rows].reverse()} keyExtractor={(m) => m.id} renderItem={render} keyboardShouldPersistTaps="handled"
            contentContainerStyle={{ padding: 16, gap: 20 }}
            ListEmptyComponent={<T tone="soft">Ask a question, or have {me.assistant.name} set a reminder, add a task, check the weather, or look at a photo or file you attach.</T>} />
        )}
        {!!chat.error && <T tone="danger" style={{ paddingHorizontal: 16, paddingBottom: 8 }}>{chat.error}</T>}
        {voice.state === "listening" && <T tone="accent" style={{ paddingHorizontal: 16, paddingBottom: 6 }}>Listening. Tap the microphone when you finish.</T>}
        <Tray files={files} />
        <View style={{ flexDirection: "row", alignItems: "flex-end", margin: 12, marginTop: 0, padding: 4, borderWidth: 1, borderColor: theme.line, borderRadius: 12, backgroundColor: theme.panel }}>
          <IconButton name="attach" label="Attach photos or files" onPress={files.choose} />
          <TextInput accessibilityLabel="Message" placeholder={`Message ${me.assistant.name}`} placeholderTextColor={theme.soft} value={text} onChangeText={setText} multiline maxLength={8000}
            style={{ flex: 1, color: theme.ink, fontSize: 16, minHeight: 48, maxHeight: 140, paddingHorizontal: 12, paddingVertical: 12 }} />
          <Pressable accessibilityRole="button" accessibilityLabel={{ idle: "Talk", listening: "Finish talking", working: "Reading your recording", speaking: "Stop speaking" }[voice.state]} {...talk} disabled={voice.state === "working"} style={s.icon}>
            {voice.state === "working" ? <ActivityIndicator color={theme.soft} /> : <Icon name={({ idle: "mic-outline", listening: "mic", speaking: "volume-mute" } as const)[voice.state]} tone={voice.state === "idle" ? "soft" : "signal"} />}
          </Pressable>
          {draft ? <IconButton name="stop-circle-outline" tone="ink" label="Stop answering" onPress={() => live.send({ type: "chat.cancel" })} />
            : <IconButton name="arrow-up-circle" size={30} tone={text.trim() || files.ready.length ? "signal" : "line"} label="Send" onPress={() => send(text)} />}
        </View>
      </KeyboardAvoidingView>
      {history && <History close={() => setHistory(false)} open={(id) => void open(id)} />}
    </Screen>
  )
}
