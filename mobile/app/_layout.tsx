import { Stack } from "expo-router"
import * as SplashScreen from "expo-splash-screen"
import { StatusBar } from "expo-status-bar"
import { useEffect } from "react"
import { SafeAreaProvider } from "react-native-safe-area-context"
import { cancelPhoneSchedule } from "../src/reminders"
import { API_URL, SessionProvider, useSession } from "../src/session"
import { Button, Screen, T, ThemeProvider, useTheme } from "../src/ui"

void SplashScreen.preventAutoHideAsync()

function Problem({ title, body, retry }: { title: string; body: string; retry?: () => void }) {
  return <Screen title={title}><T tone="soft">{body}</T>{retry && <Button label="Try again" onPress={retry} />}</Screen>
}

function Root() {
  const { status, retry } = useSession()
  const theme = useTheme()
  useEffect(() => { if (status !== "loading") void SplashScreen.hideAsync() }, [status])
  // Also covers being signed out from another device.
  useEffect(() => { if (status === "out") void cancelPhoneSchedule() }, [status])
  if (!API_URL) return <Problem title="Setup needed" body="This build has no server address. Set EXPO_PUBLIC_API_URL and build the app again." />
  if (status === "loading") return null
  if (status === "unreachable") return <Problem title="The server can't be reached" body="Check your connection. If the service has been idle, it can take up to a minute to start." retry={retry} />
  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: theme.ground } }}>
      <Stack.Protected guard={status === "in"}><Stack.Screen name="(tabs)" /></Stack.Protected>
      <Stack.Protected guard={status === "out"}><Stack.Screen name="welcome" /></Stack.Protected>
    </Stack>
  )
}

function Themed() {
  const { me } = useSession()
  return <ThemeProvider name={me?.profile.theme}><StatusBar style={me?.profile.theme === "light" ? "dark" : "light"} /><Root /></ThemeProvider>
}

export default function Layout() {
  useEffect(() => { if (!API_URL) void SplashScreen.hideAsync() }, [])
  return <SafeAreaProvider><SessionProvider><Themed /></SessionProvider></SafeAreaProvider>
}
