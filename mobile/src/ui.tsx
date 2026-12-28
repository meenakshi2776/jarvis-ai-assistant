import Ionicons from "@expo/vector-icons/Ionicons"
import { createContext, useContext, type ComponentProps, type ReactNode } from "react"
import {
  ActivityIndicator, Pressable, ScrollView, StyleSheet, Switch, Text as RNText, TextInput, View,
  type StyleProp, type TextInputProps, type TextProps, type ViewStyle,
} from "react-native"
import { SafeAreaView } from "react-native-safe-area-context"

const dark = { ground: "#0d2329", panel: "#143139", raised: "#1d404a", line: "#2c525d", ink: "#eaf1ed", soft: "#a3babc", signal: "#f4b63f", accent: "#f7c766", danger: "#ff9580", good: "#86d6b4" }
const light: typeof dark = { ground: "#e9f0ee", panel: "#fbfdfc", raised: "#dce7e4", line: "#bfd0cc", ink: "#10292f", soft: "#48636a", signal: "#f0ae30", accent: "#7a4e00", danger: "#a93420", good: "#14694a" }
export type Theme = typeof dark
export const ON_SIGNAL = "#1b1403"
const ThemeContext = createContext(dark)
export const useTheme = () => useContext(ThemeContext)
export const ThemeProvider = ({ name, children }: { name?: string; children: ReactNode }) =>
  <ThemeContext value={name === "light" ? light : dark}>{children}</ThemeContext>

const WEIGHT = { regular: "400", strong: "600", title: "700" } as const

export function T({ size = 16, tone = "ink", weight = "regular", style, ...rest }: TextProps & { size?: number; tone?: keyof Theme; weight?: keyof typeof WEIGHT }) {
  const theme = useTheme()
  return <RNText {...rest} style={[{ color: theme[tone], fontSize: size, lineHeight: Math.round(size * (size > 20 ? 1.2 : 1.45)), fontWeight: WEIGHT[weight] }, style]} />
}

export function Screen({ title, action, children, scroll = true }: { title?: string; action?: ReactNode; children: ReactNode; scroll?: boolean }) {
  const theme = useTheme()
  const head = title ? <View style={s.head}><T size={28} weight="title" accessibilityRole="header" style={s.grow}>{title}</T>{action}</View> : null
  return (
    <SafeAreaView edges={["top", "left", "right"]} style={{ flex: 1, backgroundColor: theme.ground }}>
      {scroll
        ? <ScrollView contentContainerStyle={s.page} keyboardShouldPersistTaps="handled">{head}{children}</ScrollView>
        : <View style={{ flex: 1 }}>{head && <View style={{ paddingHorizontal: 16 }}>{head}</View>}{children}</View>}
    </SafeAreaView>
  )
}

type IconName = ComponentProps<typeof Ionicons>["name"]
export const Icon = ({ name, size = 22, tone = "soft", color }: { name: IconName; size?: number; tone?: keyof Theme; color?: string }) => {
  const theme = useTheme()
  return <Ionicons name={name} size={size} color={color ?? theme[tone]} />
}

export function Button({ label, onPress, kind = "main", busy, disabled, icon, style }: {
  label: string; onPress: () => void; kind?: "main" | "plain" | "danger"; busy?: boolean; disabled?: boolean; icon?: IconName; style?: StyleProp<ViewStyle>
}) {
  const theme = useTheme()
  const color = kind === "main" ? ON_SIGNAL : kind === "danger" ? theme.danger : theme.ink
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled: !!(busy || disabled), busy }} disabled={busy || disabled} onPress={onPress}
      style={({ pressed }) => [s.button, kind === "main" ? { backgroundColor: theme.signal } : { borderWidth: 1, borderColor: kind === "danger" ? theme.danger : theme.line }, { opacity: disabled || busy ? 0.55 : pressed ? 0.8 : 1 }, style]}>
      {busy ? <ActivityIndicator color={color} /> : icon && <Ionicons name={icon} size={18} color={color} />}
      <RNText style={{ color, fontSize: 16, fontWeight: "600" }}>{label}</RNText>
    </Pressable>
  )
}

export function IconButton({ name, label, onPress, tone, size }: { name: IconName; label: string; onPress: () => void; tone?: keyof Theme; size?: number }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({ pressed }) => [s.icon, pressed && { opacity: 0.6 }]}><Icon name={name} tone={tone} size={size} /></Pressable>
}

export function Field({ label, hint, ...input }: TextInputProps & { label: string; hint?: string }) {
  const theme = useTheme()
  return (
    <View style={{ gap: 6 }}>
      <T weight="strong">{label}</T>
      <TextInput accessibilityLabel={label} placeholderTextColor={theme.soft} {...input}
        style={[s.input, { borderColor: theme.line, backgroundColor: theme.panel, color: theme.ink }, input.multiline && { minHeight: 88, textAlignVertical: "top" }]} />
      {hint && <T size={14} tone="soft">{hint}</T>}
    </View>
  )
}

export function Choice<V extends string>({ label, value, options, onChange }: { label: string; value: V; options: Record<V, string>; onChange: (value: V) => void }) {
  const theme = useTheme()
  return (
    <View style={{ gap: 6 }}>
      <T weight="strong">{label}</T>
      <View style={s.wrap} accessibilityRole="radiogroup">
        {(Object.keys(options) as V[]).map((key) => (
          <Pressable key={key} accessibilityRole="radio" accessibilityState={{ checked: key === value }} onPress={() => onChange(key)}
            style={[s.choice, { borderColor: key === value ? theme.signal : theme.line, backgroundColor: key === value ? theme.raised : "transparent" }]}>
            <T weight={key === value ? "strong" : "regular"} tone={key === value ? "ink" : "soft"}>{options[key]}</T>
          </Pressable>
        ))}
      </View>
    </View>
  )
}

export function Toggle({ label, hint, value, onChange }: { label: string; hint?: string; value: boolean; onChange: (value: boolean) => void }) {
  const theme = useTheme()
  return (
    <View style={s.toggle}>
      <View style={s.grow}><T weight="strong">{label}</T>{hint && <T size={14} tone="soft">{hint}</T>}</View>
      <Switch accessibilityLabel={label} value={value} onValueChange={onChange} trackColor={{ true: theme.signal, false: theme.line }} thumbColor={theme.ink} />
    </View>
  )
}

export function Row({ children, last }: { children: ReactNode; last?: boolean }) {
  const theme = useTheme()
  return <View style={[s.row, !last && { borderBottomWidth: StyleSheet.hairlineWidth, borderColor: theme.line }]}>{children}</View>
}

export function Load({ data, error, retry, empty }: { data: unknown[] | null; error: string | null; retry: () => void; empty: string }) {
  if (!data && error) return <View style={{ gap: 12, paddingVertical: 12 }}><T tone="danger">{error}</T><Button kind="plain" label="Try again" onPress={retry} /></View>
  if (!data) return <ActivityIndicator style={{ padding: 24 }} />
  return data.length ? null : <T tone="soft" style={{ paddingVertical: 12 }}>{empty}</T>
}

export const s = StyleSheet.create({
  page: { padding: 16, paddingBottom: 40, gap: 16, width: "100%", maxWidth: 680, alignSelf: "center" },
  head: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 8 },
  grow: { flex: 1, minWidth: 0 },
  wrap: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  button: { minHeight: 48, borderRadius: 8, paddingHorizontal: 18, flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center" },
  icon: { width: 48, height: 48, alignItems: "center", justifyContent: "center" },
  input: { minHeight: 48, borderWidth: 1, borderRadius: 8, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
  choice: { minHeight: 44, borderWidth: 1, borderRadius: 8, paddingHorizontal: 14, justifyContent: "center" },
  toggle: { flexDirection: "row", alignItems: "center", gap: 16, minHeight: 56, paddingVertical: 6 },
  row: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: 56, paddingVertical: 6 },
})
