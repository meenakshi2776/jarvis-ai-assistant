import * as DocumentPicker from "expo-document-picker"
import { useRouter } from "expo-router"
import { useState } from "react"
import { Alert, View } from "react-native"
import { when } from "@shared/time"
import type { Doc } from "@shared/types"
import { DOCUMENT_TYPES, isPhoto, upload } from "../../src/attach"
import { api, attempt, useData } from "../../src/session"
import { Button, IconButton, Load, Row, s, Screen, T } from "../../src/ui"

export default function Files() {
  const { data, error, reload } = useData<Doc[]>("/api/documents", ["documents"])
  const [busy, setBusy] = useState(false)
  const router = useRouter()
  const add = async () => {
    const picked = await DocumentPicker.getDocumentAsync({ type: ["image/*", ...DOCUMENT_TYPES], copyToCacheDirectory: true })
    if (picked.canceled) return
    setBusy(true)
    await attempt(async () => {
      await upload(picked.assets[0])
      await reload()
    })
    setBusy(false)
  }
  return (
    <Screen title="Files">
      <T tone="soft">Photos and documents you add here or in chat, up to 10 MB each. Ask about a document in any conversation.</T>
      <Button label="Add a file" icon="document-attach-outline" busy={busy} onPress={() => void add()} />
      <View>
        <Load data={data} error={error} retry={reload} empty="No files yet." />
        {data?.map((d) => (
          <Row key={d.id}>
            <View style={s.grow}><T>{d.filename}</T><T size={14} tone="soft">{d.pages > 1 ? `${d.pages} pages, ` : ""}added {when(d.created_at)}</T></View>
            <IconButton name="chatbubble-ellipses-outline" label={`${isPhoto(d) ? "Describe" : "Summarise"} ${d.filename}`} onPress={() => router.navigate({ pathname: "/chat", params: { ask: isPhoto(d) ? "Describe this photo." : `Summarise the document “${d.filename}”.`, attach: JSON.stringify({ id: d.id, filename: d.filename, content_type: d.content_type }), nonce: String(Date.now()) } })} />
            <IconButton name="trash-outline" size={18} label={`Delete ${d.filename}`} onPress={() => Alert.alert("Delete file?", "The assistant can no longer use it.", [
              { text: "Cancel", style: "cancel" },
              { text: "Delete", style: "destructive", onPress: () => void attempt(() => api.delete(`/api/documents/${d.id}`)).then(reload) },
            ])} />
          </Row>
        ))}
      </View>
    </Screen>
  )
}
