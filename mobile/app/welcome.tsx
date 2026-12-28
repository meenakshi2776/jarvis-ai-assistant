import { useState } from "react"
import { KeyboardAvoidingView, Linking, Platform } from "react-native"
import { API_URL, api, errorText, useSession } from "../src/session"
import { Button, Field, Screen, T } from "../src/ui"

export default function Welcome() {
  const { enter } = useSession()
  const [registering, setRegistering] = useState(true)
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    setBusy(true); setError("")
    try {
      if (registering) await api.register(email.trim(), password, name.trim())
      else await api.login(email.trim(), password)
      await enter()
    } catch (e) { setError(errorText(e)); setBusy(false) }
  }
  const ready = email.includes("@") && (registering ? password.length >= 10 && !!name.trim() : !!password)
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : "height"}>
      <Screen>
        <T size={18} weight="strong" tone="accent" style={{ marginTop: 24 }}>JARVIS AI</T>
        <T size={36} weight="title" accessibilityRole="header">{registering ? "Say it once and it gets done." : "Welcome back"}</T>
        {registering && <T tone="soft">A personal assistant you can talk to. It keeps your reminders, tasks and files in step across your devices.</T>}
        {registering && <Field label="Your name" value={name} onChangeText={setName} autoComplete="name" maxLength={80} />}
        <Field label="Email" value={email} onChangeText={setEmail} autoComplete="email" keyboardType="email-address" autoCapitalize="none" autoCorrect={false} />
        <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry autoCapitalize="none"
          autoComplete={registering ? "new-password" : "current-password"} hint={registering ? "At least 10 characters." : undefined} maxLength={128} onSubmitEditing={() => { if (ready) void submit() }} />
        {!!error && <T tone="danger" accessibilityLiveRegion="polite">{error}</T>}
        <Button label={registering ? "Create account" : "Sign in"} onPress={() => void submit()} busy={busy} disabled={!ready} />
        <Button kind="plain" label={registering ? "I already have an account" : "Create an account"} onPress={() => { setRegistering(!registering); setError("") }} />
        {!registering && <Button kind="plain" label="Forgot your password?" onPress={() => void Linking.openURL(`${API_URL}/forgot`)} />}
        <T size={14} tone="soft" accessibilityRole="link" onPress={() => void Linking.openURL(`${API_URL}/privacy`)} style={{ textDecorationLine: "underline", paddingVertical: 12 }}>How your data is handled</T>
      </Screen>
    </KeyboardAvoidingView>
  )
}
