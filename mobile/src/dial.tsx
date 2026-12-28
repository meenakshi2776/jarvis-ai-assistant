import { useEffect, useRef } from "react"
import { ActivityIndicator, Pressable, View } from "react-native"
import Svg, { Circle, Line } from "react-native-svg"
import { dayFraction } from "@shared/time"
import { Icon, ON_SIGNAL, T, useTheme } from "./ui"
import { useTalk, type Voice } from "./voice"

export interface DayMark { at: Date; label: string; kind: "task" | "reminder" }
const TICKS = 96
const point = (fraction: number, radius: number) => {
  const a = fraction * Math.PI * 2 - Math.PI / 2
  return [160 + Math.cos(a) * radius, 160 + Math.sin(a) * radius] as const
}
const LABEL = { idle: "Talk", listening: "Finish", working: "Reading", speaking: "Stop" }

/** The day as a ring, midnight at the top. While listening the ring follows the voice. */
export function Dial({ voice, marks, now, size }: { voice: Voice; marks: DayMark[]; now: Date; size: number }) {
  const theme = useTheme()
  const talk = useTalk(voice)
  const levels = useRef<number[]>(new Array(TICKS / 2 + 1).fill(0))
  const listening = voice.state === "listening"
  useEffect(() => { if (!listening) levels.current.fill(0) }, [listening])
  if (listening) levels.current = [voice.level, voice.level, voice.level, ...levels.current].slice(0, TICKS / 2 + 1)
  const passed = dayFraction(now)
  const [x1, y1] = point(passed, 142), [x2, y2] = point(passed, 112)
  return (
    <View style={{ width: size, height: size, alignSelf: "center", alignItems: "center", justifyContent: "center" }}>
      <Svg viewBox="0 0 320 320" width={size} height={size} style={{ position: "absolute" }} accessible accessibilityRole="image" accessibilityLabel={`Your day. ${marks.length} items are marked.`}>
        {Array.from({ length: TICKS }, (_, i) => {
          const hour = i % 4 === 0
          const [ax, ay] = point(i / TICKS, 142)
          const rest = i % 24 === 0 ? 122 : hour ? 128 : 135
          const [bx, by] = point(i / TICKS, listening ? 134 - levels.current[Math.min(i, TICKS - i)] * 34 : rest)
          return <Line key={i} x1={ax} y1={ay} x2={bx} y2={by} strokeLinecap="round" strokeWidth={hour ? 2.4 : 1.6}
            stroke={listening ? theme.signal : i / TICKS <= passed ? theme.soft : theme.line} />
        })}
        {marks.map((m, i) => {
          const [cx, cy] = point(dayFraction(m.at), 152)
          return <Circle key={i} cx={cx} cy={cy} r={5} strokeWidth={2.5} stroke={theme.signal} fill={m.kind === "reminder" ? theme.signal : theme.ground} />
        })}
        {!listening && <Line x1={x1} y1={y1} x2={x2} y2={y2} stroke={theme.signal} strokeWidth={4} strokeLinecap="round" />}
      </Svg>
      <Pressable accessibilityRole="button" accessibilityLabel={LABEL[voice.state]} accessibilityHint="Tap to start and finish, or hold while you speak"
        disabled={voice.state === "working"} {...talk}
        style={({ pressed }) => ({ width: size * 0.52, height: size * 0.52, borderRadius: size, backgroundColor: theme.signal, alignItems: "center", justifyContent: "center", gap: 4, transform: [{ scale: pressed ? 0.97 : 1 }] })}>
        {voice.state === "working" ? <ActivityIndicator size="large" color={ON_SIGNAL} />
          : <Icon size={40} color={ON_SIGNAL} name={{ idle: "mic" as const, listening: "stop" as const, speaking: "volume-mute" as const }[voice.state]} />}
        <T size={19} weight="strong" style={{ color: ON_SIGNAL }}>{LABEL[voice.state]}</T>
      </Pressable>
    </View>
  )
}
