import { useCallback, useEffect, useRef, useState } from "react"
import { speakable } from "@shared/chat"
import type { Assistant } from "@shared/types"
import { api, errorText } from "./app"

export type VoiceState = "idle" | "listening" | "working" | "speaking"

interface Recognition extends EventTarget {
  lang: string; interimResults: boolean; continuous: boolean
  start(): void; stop(): void; abort(): void
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
}
type RecognitionClass = new () => Recognition

const recognitionClass = (): RecognitionClass | undefined => {
  const w = window as unknown as Record<string, RecognitionClass | undefined>
  return w.SpeechRecognition ?? w.webkitSpeechRecognition
}

const MIC_ERRORS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings, then try again.",
  "service-not-allowed": "Speech recognition is blocked in this browser. Try Chrome, Edge or Safari.",
  "audio-capture": "No microphone was found. Connect one and try again.",
  network: "Speech recognition needs an internet connection.",
  "no-speech": "Nothing was heard. Try again a little closer to the microphone.",
  "language-not-supported": "This browser cannot recognise that language. Choose another in Settings.",
}

export function micError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ""
  if (name === "NotAllowedError") return MIC_ERRORS["not-allowed"]
  if (name === "NotFoundError") return MIC_ERRORS["audio-capture"]
  if (name === "NotReadableError") return "Another app is using the microphone. Close it and try again."
  return errorText(error)
}

/**
 * Speech in and out. Uses the browser's own recogniser where it has one, and otherwise records and
 * sends the clip to the server.
 */
export function useVoice(settings: Assistant, onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<VoiceState>("idle")
  const [interim, setInterim] = useState("")
  const level = useRef(0)
  const stopper = useRef<((keep: boolean) => void) | null>(null)
  const handlers = useRef({ onText, onError })
  handlers.current = { onText, onError }

  const silence = useCallback(() => {
    window.speechSynthesis?.cancel()
    setState((s) => (s === "speaking" ? "idle" : s))
  }, [])

  const speak = useCallback((markdown: string) => {
    const synth = window.speechSynthesis
    const text = speakable(markdown)
    if (!synth) return handlers.current.onError("This browser cannot read text aloud.")
    if (!text) return
    synth.cancel()
    // Some browsers stop long utterances part way, so speak a few sentences at a time.
    const parts = text.match(/.{1,220}(?:[.!?।]+\s|\s|$)/g) ?? [text]
    const voice = synth.getVoices().find((v) => v.voiceURI === settings.voice)
    setState("speaking")
    parts.forEach((part, i) => {
      const u = new SpeechSynthesisUtterance(part)
      u.lang = voice?.lang ?? settings.language
      if (voice) u.voice = voice
      u.rate = settings.speech_rate / 100
      if (i === parts.length - 1) u.onend = () => setState((s) => (s === "speaking" ? "idle" : s))
      u.onerror = (e) => {
        setState((s) => (s === "speaking" ? "idle" : s))
        if (e.error !== "interrupted" && e.error !== "canceled") handlers.current.onError("The browser could not read that aloud.")
      }
      synth.speak(u)
    })
  }, [settings.voice, settings.language, settings.speech_rate])

  const recognise = useCallback((Recogniser: RecognitionClass) => {
    const r = new Recogniser()
    let heard = "", keep = true, failed = false
    r.lang = settings.language
    r.interimResults = true
    r.continuous = false
    r.onresult = (e) => {
      heard = Array.from(e.results, (x) => x[0].transcript).join(" ")
      setInterim(heard)
      level.current = 0.4 + Math.random() * 0.5  // the browser gives no volume, only new words
    }
    r.onerror = (e) => {
      failed = true
      if (e.error !== "aborted") handlers.current.onError(MIC_ERRORS[e.error] ?? "Speech recognition stopped. Try again.")
    }
    r.onend = () => {
      stopper.current = null
      level.current = 0
      setInterim("")
      setState("idle")
      if (keep && !failed) {
        if (heard.trim()) handlers.current.onText(heard.trim())
        else handlers.current.onError(MIC_ERRORS["no-speech"])
      }
    }
    stopper.current = (k) => { keep = k; if (k) r.stop(); else r.abort() }
    r.start()
    setState("listening")
  }, [settings.language])

  const record = useCallback(async () => {
    const { transcription } = await api.get<{ transcription: boolean }>("/api/voice/status")
    if (!transcription || !window.MediaRecorder) {
      return handlers.current.onError("Voice input does not work in this browser. Use Chrome, Edge or Safari, or type instead.")
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported(t))
    const recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined)
    const context = new AudioContext()
    const analyser = context.createAnalyser()
    context.createMediaStreamSource(stream).connect(analyser)
    const samples = new Uint8Array(analyser.fftSize)
    const chunks: Blob[] = []
    let keep = true
    const meter = setInterval(() => {
      analyser.getByteTimeDomainData(samples)
      level.current = Math.min(1, Math.max(...samples.map((s) => Math.abs(s - 128))) / 60)
    }, 60)
    const limit = setTimeout(() => stopper.current?.(true), 60000)
    recorder.ondataavailable = (e) => chunks.push(e.data)
    recorder.onstop = async () => {
      clearInterval(meter); clearTimeout(limit)
      level.current = 0
      stopper.current = null
      stream.getTracks().forEach((t) => t.stop())
      void context.close()
      if (!keep) return setState("idle")
      setState("working")
      try {
        const form = new FormData()
        const extension = (recorder.mimeType.split(";")[0].split("/")[1] ?? "webm").replace("mpeg", "mp3")
        form.append("file", new Blob(chunks, { type: recorder.mimeType }), `speech.${extension}`)
        form.append("language", settings.language)
        const { text } = await api.post<{ text: string }>("/api/voice/transcribe", form)
        setState("idle")
        if (text) handlers.current.onText(text)
        else handlers.current.onError(MIC_ERRORS["no-speech"])
      } catch (e) {
        setState("idle")
        handlers.current.onError(errorText(e))
      }
    }
    stopper.current = (k) => { keep = k; if (recorder.state !== "inactive") recorder.stop() }
    recorder.start()
    setState("listening")
  }, [settings.language])

  const listen = useCallback(async () => {
    if (stopper.current) return
    silence()
    try {
      const Recogniser = recognitionClass()
      if (Recogniser) recognise(Recogniser)
      else await record()
    } catch (e) {
      stopper.current = null
      setState("idle")
      handlers.current.onError(micError(e))
    }
  }, [recognise, record, silence])

  const finish = useCallback(() => stopper.current?.(true), [])
  const cancel = useCallback(() => stopper.current?.(false), [])

  useEffect(() => () => { stopper.current?.(false); window.speechSynthesis?.cancel() }, [])

  return { state, interim, level, listen, finish, cancel, speak, silence }
}

export type Voice = ReturnType<typeof useVoice>

/**
 * One button for both habits: tap to start and tap to finish, or hold while speaking.
 * Keyboard users get the tap behaviour through click.
 */
export function useTalkButton(voice: Voice) {
  const pressed = useRef(0)
  const viaPointer = useRef(false)
  const toggle = () => {
    if (voice.state === "listening") voice.finish()
    else if (voice.state === "speaking") voice.silence()
    else if (voice.state === "idle") void voice.listen()
  }
  return {
    onPointerDown: (e: React.PointerEvent) => {
      if (e.button !== 0) return
      viaPointer.current = true
      pressed.current = voice.state === "idle" ? Date.now() : 0
      toggle()
    },
    onPointerUp: () => { if (pressed.current && Date.now() - pressed.current > 500) voice.finish() },
    onClick: () => { if (!viaPointer.current) toggle(); viaPointer.current = false },
  }
}
