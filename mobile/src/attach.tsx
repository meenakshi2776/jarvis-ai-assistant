import * as DocumentPicker from "expo-document-picker"
import { File } from "expo-file-system"
import * as ImagePicker from "expo-image-picker"
import { useEffect, useRef, useState } from "react"
import { ActionSheetIOS, ActivityIndicator, Alert, Image, Linking, Modal, Platform, Pressable, View } from "react-native"
import type { Attachment, Doc } from "@shared/types"
import { API_URL, api, errorText } from "./session"
import { Icon, IconButton, T, useTheme } from "./ui"

export const MAX_FILES = 5
export const MAX_PHOTOS = 3
export const DOCUMENT_TYPES = [
  "application/pdf", "text/plain", "text/markdown", "text/csv", "text/comma-separated-values",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
]
export const isPhoto = (a: { content_type: string }) => a.content_type.startsWith("image/")

interface Picked { uri: string; name: string; photo: boolean }
interface Item extends Picked { key: number; doc?: Doc }

export async function upload(file: { uri: string; name: string }): Promise<Doc> {
  const form = new FormData()
  form.append("file", new File(file.uri) as unknown as Blob, file.name)
  return api.post<Doc>("/api/documents", form)
}

// JPEG output also converts iPhone HEIC photos, which the server does not read.
const PHOTO: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], quality: 0.7, exif: false }
const photos = (r: ImagePicker.ImagePickerResult): Picked[] =>
  r.canceled ? [] : r.assets.map((a, i) => ({ uri: a.uri, name: `${(a.fileName ?? `photo-${i + 1}`).replace(/\.[^.]*$/, "")}.${/\.(png|webp|gif)$/i.exec(a.uri)?.[1] ?? "jpg"}`, photo: true }))

async function camera(): Promise<Picked[]> {
  if (!(await ImagePicker.requestCameraPermissionsAsync()).granted) {
    Alert.alert("Camera access is off", "Allow the camera in the phone's settings to take a photo here.",
      [{ text: "Not now" }, { text: "Open settings", onPress: () => void Linking.openSettings() }])
    return []
  }
  return photos(await ImagePicker.launchCameraAsync(PHOTO))
}
const library = async () => photos(await ImagePicker.launchImageLibraryAsync({ ...PHOTO, allowsMultipleSelection: true, selectionLimit: MAX_PHOTOS }))
const documents = async (): Promise<Picked[]> => {
  const r = await DocumentPicker.getDocumentAsync({ type: DOCUMENT_TYPES, multiple: true, copyToCacheDirectory: true })
  return r.canceled ? [] : r.assets.map((a) => ({ uri: a.uri, name: a.name, photo: false }))
}

export function useAttachments() {
  const [items, setItems] = useState<Item[]>([])
  const current = useRef(items)
  const next = useRef(0)
  const change = (update: (items: Item[]) => Item[]) => { current.current = update(current.current); setItems(current.current) }

  const add = async (source: () => Promise<Picked[]>) => {
    try {
      const picked = await source()
      await Promise.all(picked.map(async (p) => {
        const tooMany = current.current.length >= MAX_FILES || (p.photo && current.current.filter((i) => i.photo).length >= MAX_PHOTOS)
        if (tooMany) return Alert.alert("Too many files", `One message can hold ${MAX_FILES} files, of which ${MAX_PHOTOS} can be photos.`)
        const key = next.current++
        change((all) => [...all, { ...p, key }])
        try {
          const doc = await upload(p)
          if (current.current.some((i) => i.key === key)) change((all) => all.map((i) => (i.key === key ? { ...i, doc } : i)))
          else void api.delete(`/api/documents/${doc.id}`).catch(() => {})
        } catch (e) {
          change((all) => all.filter((i) => i.key !== key))
          Alert.alert(`Couldn't attach ${p.name}`, errorText(e))
        }
      }))
    } catch (e) { Alert.alert("Couldn't open that", errorText(e)) }
  }
  const choose = () => {
    const options = [["Take a photo", camera], ["Choose photos", library], ["Choose files", documents]] as const
    if (Platform.OS === "ios") {
      ActionSheetIOS.showActionSheetWithOptions({ options: [...options.map(([label]) => label), "Cancel"], cancelButtonIndex: 3 }, (i) => { if (i < 3) void add(options[i][1]) })
    } else Alert.alert("Attach", undefined, options.map(([text, source]) => ({ text, onPress: () => void add(source) })), { cancelable: true })
  }
  const remove = (item: Item) => {
    change((all) => all.filter((i) => i.key !== item.key))
    if (item.doc) void api.delete(`/api/documents/${item.doc.id}`).catch(() => {})
  }
  const clear = () => change(() => [])
  const ready: Attachment[] = items.flatMap((i) => (i.doc ? [{ id: i.doc.id, filename: i.doc.filename, content_type: i.doc.content_type }] : []))
  return { items, ready, choose, remove, clear, uploading: items.some((i) => !i.doc) }
}
export type Attachments = ReturnType<typeof useAttachments>

export function Tray({ files }: { files: Attachments }) {
  const theme = useTheme()
  if (!files.items.length) return null
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, paddingHorizontal: 16, paddingBottom: 10 }}>
      {files.items.map((i) => (
        <View key={i.key} style={{ flexDirection: "row", alignItems: "center", borderRadius: 8, backgroundColor: theme.raised, maxWidth: "100%" }}>
          {i.photo ? <Image source={{ uri: i.uri }} accessibilityLabel={i.name} style={{ width: 64, height: 64, borderRadius: 8, opacity: i.doc ? 1 : 0.5 }} />
            : <T size={14} numberOfLines={1} style={{ paddingLeft: 12, maxWidth: 160 }}>{i.name}</T>}
          {!i.doc && <ActivityIndicator accessibilityLabel={`Uploading ${i.name}`} color={theme.signal} style={{ marginLeft: 8 }} />}
          <IconButton name="close" size={18} label={`Remove ${i.name}`} onPress={() => files.remove(i)} />
        </View>
      ))}
    </View>
  )
}

function Photo({ file }: { file: Attachment }) {
  const theme = useTheme()
  const [token, setToken] = useState<string | null>(null)
  const [gone, setGone] = useState(false)
  const [open, setOpen] = useState(false)
  useEffect(() => { api.accessToken().then(setToken, () => setGone(true)) }, [])
  if (gone) return <T size={14} tone="soft">{file.filename} was deleted</T>
  if (!token) return <View style={{ width: 200, height: 150, borderRadius: 12, backgroundColor: theme.raised }} />
  const source = { uri: `${API_URL}/api/documents/${file.id}/file`, headers: { Authorization: `Bearer ${token}` } }
  return (
    <>
      <Pressable accessibilityRole="imagebutton" accessibilityLabel={`Open ${file.filename}`} onPress={() => setOpen(true)}>
        <Image source={source} onError={() => setGone(true)} style={{ width: 200, height: 150, borderRadius: 12, backgroundColor: theme.raised }} />
      </Pressable>
      {open && (
        <Modal onRequestClose={() => setOpen(false)}>
          <Pressable accessibilityRole="button" accessibilityLabel="Close photo" onPress={() => setOpen(false)} style={{ flex: 1, backgroundColor: "#000" }}>
            <Image source={source} resizeMode="contain" style={{ flex: 1 }} />
          </Pressable>
        </Modal>
      )}
    </>
  )
}

export function MessageFiles({ files }: { files: Attachment[] }) {
  const theme = useTheme()
  if (!files.length) return null
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "flex-end", gap: 8 }}>
      {files.map((f) => isPhoto(f) ? <Photo key={f.id} file={f} /> : (
        <View key={f.id} style={{ flexDirection: "row", gap: 8, padding: 10, borderWidth: 1, borderColor: theme.line, borderRadius: 8 }}>
          <Icon name="document-text-outline" size={20} /><T size={14} style={{ flexShrink: 1 }}>{f.filename}</T>
        </View>
      ))}
    </View>
  )
}
