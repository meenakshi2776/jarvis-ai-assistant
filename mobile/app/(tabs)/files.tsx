import * as DocumentPicker from "expo-document-picker"
import { File } from "expo-file-system"
import { useRouter } from "expo-router"
import { useState } from "react"
import { Alert, View } from "react-native"
import { when } from "@shared/time"
import type { Doc } from "@shared/types"
import { api, attempt, useData } from "../../src/session"
import { Button, IconButton, Load, Row, s, Screen, T } from "../../src/ui"

export default function Files() {
  const { data, error, reload } = useData<Doc[]>("/api/documents", ["documents"])
  const [busy, setBusy] = useState(false)
  const router = useRouter()
  const add = async () => {
    const picked = await DocumentPicker.getDocumentAsync({ type: ["application/pdf", "text/plain", "text/markdown", "text/csv", "text/comma-separated-values"], copyToCacheDirectory: true })
    if (picked.canceled) return
    setBusy(true)
    await attempt(async () => {
      const form = new FormData()
      form.append("file", new File(picked.assets[0].uri) as unknown as Blob, picked.assets[0].name)
      await api.post("/api/documents", form)
      await reload()
    })
    setBusy(false)
  }
  return (
    <Screen title="Files">
      <T tone="soft">Add a PDF, TXT, MD or CSV file up to 10 MB, then ask about it in chat. Answers name the file and page they came from.</T>
      <Button label="Add a file" icon="document-attach-outline" busy={busy} onPress={() => void add()} />
      <View>
        <Load data={data} error={error} retry={reload} empty="No files yet." />
        {data?.map((d) => (
          <Row key={d.id}>
            <View style={s.grow}><T>{d.filename}</T><T size={14} tone="soft">{d.pages > 1 ? `${d.pages} pages, ` : ""}added {when(d.created_at)}</T></View>
            <IconButton name="chatbubble-ellipses-outline" label={`Summarise ${d.filename}`} onPress={() => router.navigate({ pathname: "/chat", params: { ask: `Summarise the document “${d.filename}”.`, nonce: String(Date.now()) } })} />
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
