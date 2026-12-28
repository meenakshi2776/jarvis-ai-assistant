import { useEffect, useRef } from "react"
import { Loader2, Mic, Square, VolumeX } from "lucide-react"
import { dayFraction } from "@shared/time"
import { useTalkButton, type Voice } from "../voice"

export interface DayMark { at: Date; label: string; kind: "task" | "reminder" }

const TICKS = 96  // one for every quarter of an hour, midnight at the top
const point = (fraction: number, radius: number) => {
  const angle = fraction * Math.PI * 2 - Math.PI / 2
  return [160 + Math.cos(angle) * radius, 160 + Math.sin(angle) * radius] as const
}

const LABEL = { idle: "Talk", listening: "Finish", working: "Reading", speaking: "Stop" }

/** The day as a ring, with the talk button in the middle. While listening the ring follows the voice. */
export function Dial({ voice, marks, now }: { voice: Voice; marks: DayMark[]; now: Date }) {
  const ring = useRef<SVGGElement>(null)
  const button = useTalkButton(voice)
  const listening = voice.state === "listening"

  useEffect(() => {
    if (!listening) return
    const lines = Array.from(ring.current!.children) as SVGLineElement[]
    const original = lines.map((l) => [l.getAttribute("x2")!, l.getAttribute("y2")!])
    const levels = new Array<number>(TICKS / 2).fill(0)
    let frame = 0
    const draw = () => {
      levels.unshift(voice.level.current)
      levels.pop()
      voice.level.current *= 0.9
      lines.forEach((line, i) => {
        // The newest sound enters at the top and travels down both sides.
        const distance = Math.min(i, TICKS - i)
        const [x, y] = point(i / TICKS, 134 - (levels[Math.floor(distance)] ?? 0) * 34)
        line.setAttribute("x2", String(x))
        line.setAttribute("y2", String(y))
      })
      frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => {
      cancelAnimationFrame(frame)
      lines.forEach((l, i) => { l.setAttribute("x2", original[i][0]); l.setAttribute("y2", original[i][1]) })
    }
  }, [listening, voice.level])

  const passed = dayFraction(now)
  const Icon = { idle: Mic, listening: Square, working: Loader2, speaking: VolumeX }[voice.state]
  return (
    <div className="relative mx-auto aspect-square w-full max-w-88">
      <svg viewBox="0 0 320 320" className="size-full" role="img" aria-label={`Your day. ${marks.length} items are marked.`}>
        <g ref={ring} strokeLinecap="round">
          {Array.from({ length: TICKS }, (_, i) => {
            const hour = i % 4 === 0
            const [x1, y1] = point(i / TICKS, 142)
            const [x2, y2] = point(i / TICKS, i % 24 === 0 ? 122 : hour ? 128 : 135)
            return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} strokeWidth={hour ? 2.4 : 1.6}
              className={listening ? "stroke-signal" : i / TICKS <= passed ? "stroke-soft" : "stroke-line"} />
          })}
        </g>
        {marks.map((m, i) => {
          const [cx, cy] = point(dayFraction(m.at), 152)
          return (
            <circle key={i} cx={cx} cy={cy} r={m.kind === "reminder" ? 5 : 4.5} strokeWidth="2.5"
              className={m.kind === "reminder" ? "fill-signal stroke-signal" : "fill-ground stroke-signal"}>
              <title>{m.label}</title>
            </circle>
          )
        })}
        {!listening && (() => {
          const [x1, y1] = point(passed, 142), [x2, y2] = point(passed, 112)
          return <line {...{ x1, y1, x2, y2 }} strokeWidth="4" strokeLinecap="round" className="stroke-signal" />
        })()}
      </svg>
      <button type="button" {...button} disabled={voice.state === "working"}
        className="absolute inset-[24%] grid touch-none select-none place-content-center justify-items-center gap-1.5 rounded-full bg-signal text-[#1b1403] hover:brightness-105 active:scale-[.98]">
        <Icon className={`size-9 ${voice.state === "working" ? "animate-spin" : ""}`} aria-hidden />
        <span className="font-display text-xl font-semibold">{LABEL[voice.state]}</span>
      </button>
    </div>
  )
}
