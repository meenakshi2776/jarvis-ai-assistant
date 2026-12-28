import {
  RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder, useAudioRecorderState,
} from "expo-audio"
import { File } from "expo-file-system"
import * as Speech from "expo-speech"
import { useCallback, useEffect, useRef, useState } from "react"
import { Alert, AppState, Linking } from "react-native"
import { speakable } from "@shared/chat"
import type { Assistant } from "@shared/types"
import { api, errorText } from "./session"

export type VoiceState = "idle" | "listening" | "working" | "speaking"
const MAX_SECONDS = 60

/**
 * Speech in: record while the app is open, then send the clip to the server for transcription.
 * Speech out: the phone's own voices. Nothing listens in the background.
 */
export function useVoice(settings: Assistant, onText: (text: string) => void) {
  const [state, setState] = useState<VoiceState>("idle")
  const recorder = useAudioRecorder({ ...RecordingPresets.HIGH_QUALITY, isMeteringEnabled: true })
  const meter = useAudioRecorderState(recorder, 80)
  const now = useRef<VoiceState>("idle")
  const deliver = useRef(onText)
  deliver.current = onText
  const change = useCallback((next: VoiceState) => { now.current = next; setState(next) }, [])

  const silence = useCallback(() => {
    void Speech.stop()
    if (now.current === "speaking") change("idle")
  }, [change])

  const speak = useCallback((markdown: string) => {
    const text = speakable(markdown)
    if (!text) return
    void Speech.stop()
    change("speaking")
    const done = () => { if (now.current === "speaking") change("idle") }
    Speech.speak(text.slice(0, Speech.maxSpeechInputLength), {
      language: settings.language, rate: settings.speech_rate / 100, onDone: done, onStopped: done,
      onError: () => { done(); Alert.alert("Speech isn't available", "The phone has no voice for this language. Add one in the system's text-to-speech settings.") },
    })
  }, [settings.language, settings.speech_rate, change])

  const listen = useCallback(async () => {
    if (now.current !== "idle") return
    change("listening")
    try {
      const { transcription } = await api.get<{ transcription: boolean }>("/api/voice/status")
      if (!transcription) throw new Error("Speech recognition is not set up on this server. You can still type.")
      const permission = await requestRecordingPermissionsAsync()
      if (!permission.granted) {
        change("idle")
        return Alert.alert("Microphone access is off", "Allow the microphone in the phone's settings to talk to your assistant.",
          [{ text: "Not now" }, { text: "Open settings", onPress: () => void Linking.openSettings() }])
      }
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true })
      await recorder.prepareToRecordAsync()
      if ((now.current as VoiceState) !== "listening") return  // cancelled while the permission question was open
      recorder.record({ forDuration: MAX_SECONDS + 5 })
    } catch (e) {
      change("idle")
      Alert.alert("Couldn't start listening", errorText(e))
    }
  }, [recorder, change])

  const finish = useCallback(async (keep = true) => {
    if (now.current !== "listening") return
    change(keep ? "working" : "idle")
    let clip: File | null = null
    try {
      if (recorder.getStatus().isRecording) await recorder.stop()
      // Back to playback, or iOS keeps routing speech to the earpiece.
      await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true })
      if (recorder.uri) clip = new File(recorder.uri)
      if (!keep) return
      if (!clip?.exists) throw new Error("No sound was recorded. Try again.")
      const form = new FormData()
      form.append("file", clip as unknown as Blob, "speech.m4a")
      form.append("language", settings.language)
      const { text } = await api.post<{ text: string }>("/api/voice/transcribe", form)
      change("idle")
      if (text) deliver.current(text)
      else Alert.alert("Nothing was heard", "Try again a little closer to the microphone.")
    } catch (e) {
      change("idle")
      Alert.alert("Couldn't understand that", errorText(e))
    } finally {
      try { clip?.delete() } catch { /* the system clears its cache folder */ }
    }
  }, [recorder, settings.language, change])

  const finisher = useRef(finish)
  finisher.current = finish
  useEffect(() => { if (state === "listening" && meter.durationMillis > MAX_SECONDS * 1000) void finish() }, [state, meter.durationMillis, finish])
  useEffect(() => {
    const sub = AppState.addEventListener("change", (s) => { if (s === "background") void finisher.current(false) })
    return () => { sub.remove(); void Speech.stop(); void finisher.current(false) }
  }, [])

  // Metering is in decibels: about -60 for a quiet room and 0 at full volume.
  const level = state === "listening" ? Math.min(1, Math.max(0, ((meter.metering ?? -60) + 50) / 45)) : 0
  return { state, level, listen, finish, speak, silence }
}
export type Voice = ReturnType<typeof useVoice>

/** Tap to start and tap to finish, or hold while speaking. */
export function useTalk(voice: Voice) {
  const pressed = useRef(0)
  return {
    onPressIn: () => {
      pressed.current = voice.state === "idle" ? Date.now() : 0
      if (voice.state === "idle") void voice.listen()
      else if (voice.state === "listening") void voice.finish()
      else if (voice.state === "speaking") voice.silence()
    },
    onPressOut: () => { if (pressed.current && Date.now() - pressed.current > 500) void voice.finish() },
  }
}
