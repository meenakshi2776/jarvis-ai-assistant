import { Fragment, type ReactNode } from "react"
import { Linking, ScrollView, View } from "react-native"
import { T, useTheme } from "./ui"

/** The parts of Markdown that answers use: paragraphs, headings, lists, bold, code and links. */
export type Block = { kind: "text" | "heading" | "code"; text: string } | { kind: "item"; text: string; marker: string }

export function blocks(markdown: string): Block[] {
  const out: Block[] = []
  const lines = markdown.split("\n")
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.trimStart().startsWith("```")) {
      const code: string[] = []
      while (++i < lines.length && !lines[i].trimStart().startsWith("```")) code.push(lines[i])
      out.push({ kind: "code", text: code.join("\n") })
      continue
    }
    const heading = /^#{1,6}\s+(.*)/.exec(line)
    const item = /^\s*(?:([-*+])|(\d+)[.)])\s+(.*)/.exec(line)
    if (heading) out.push({ kind: "heading", text: heading[1] })
    else if (item) out.push({ kind: "item", text: item[3], marker: item[1] ? "•" : `${item[2]}.` })
    else if (line.trim()) {
      const last = out.at(-1)
      if (last?.kind === "text" && lines[i - 1]?.trim()) last.text += `\n${line}`
      else out.push({ kind: "text", text: line })
    }
  }
  return out
}

function inline(text: string, code: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|!?\[[^\]]*\]\([^)\s]+\)|https?:\/\/[^\s)]+)/g).map((part, i) => {
    const link = /^!?\[([^\]]*)\]\(([^)]+)\)$/.exec(part)
    const url = link?.[2] ?? (/^https?:\/\//.test(part) ? part : null)
    if (url && /^https?:\/\//.test(url)) {
      return <T key={i} tone="accent" accessibilityRole="link" style={{ textDecorationLine: "underline" }} onPress={() => void Linking.openURL(url)}>{link?.[1] || url}</T>
    }
    if (link) return <Fragment key={i}>{link[1]}</Fragment>
    if (part.startsWith("**") && part.length > 4) return <T key={i} weight="title">{part.slice(2, -2)}</T>
    if (part.startsWith("`") && part.length > 2) return <T key={i} style={{ fontFamily: "monospace", backgroundColor: code }}>{part.slice(1, -1)}</T>
    return <Fragment key={i}>{part}</Fragment>
  })
}

export function Markdown({ text }: { text: string }) {
  const theme = useTheme()
  return (
    <View style={{ gap: 8 }}>
      {blocks(text).map((b, i) => {
        if (b.kind === "code") return <ScrollView key={i} horizontal style={{ backgroundColor: theme.panel, borderRadius: 8 }} contentContainerStyle={{ padding: 12 }}><T selectable size={14} style={{ fontFamily: "monospace" }}>{b.text}</T></ScrollView>
        if (b.kind === "item") return <View key={i} style={{ flexDirection: "row", gap: 8 }}><T tone="soft">{b.marker}</T><T selectable style={{ flex: 1 }}>{inline(b.text, theme.raised)}</T></View>
        return <T key={i} selectable weight={b.kind === "heading" ? "title" : "regular"} size={b.kind === "heading" ? 18 : 16}>{inline(b.text, theme.raised)}</T>
      })}
    </View>
  )
}
