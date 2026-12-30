import type { ExpoConfig } from "expo/config"

// Set by `eas init`. Needed only for cloud builds and remote push notifications.
const projectId = process.env.EAS_PROJECT_ID

const config: ExpoConfig = {
  name: "JARVIS AI",
  slug: "jarvis-ai-assistant",
  version: "1.0.0",
  scheme: "jarvisai",
  orientation: "default",
  icon: "./assets/icon.png",
  userInterfaceStyle: "automatic",
  ios: {
    bundleIdentifier: "io.github.meenakshi2776.jarvis",
    supportsTablet: true,
    infoPlist: { ITSAppUsesNonExemptEncryption: false },
  },
  android: {
    package: "io.github.meenakshi2776.jarvis",
    versionCode: 1,
    adaptiveIcon: {
      foregroundImage: "./assets/adaptive-icon.png",
      monochromeImage: "./assets/monochrome.png",
      backgroundColor: "#0d2329",
    },
    permissions: ["android.permission.SCHEDULE_EXACT_ALARM"],
    blockedPermissions: ["android.permission.READ_EXTERNAL_STORAGE", "android.permission.WRITE_EXTERNAL_STORAGE", "android.permission.SYSTEM_ALERT_WINDOW"],
    allowBackup: false,
  },
  plugins: [
    "expo-router",
    "expo-secure-store",
    "expo-font",
    "expo-system-ui",
    "expo-status-bar",
    "@react-native-community/datetimepicker",
    ["expo-audio", { enableBackgroundPlayback: false, enableBackgroundRecording: false, microphonePermission: "JARVIS listens only while you press the talk button, to turn your speech into text." }],
    ["expo-image-picker", {
      photosPermission: "JARVIS uses only the photos you choose to attach to a message.",
      cameraPermission: "JARVIS uses the camera only when you take a photo to attach.",
      microphonePermission: false,
    }],
    ["expo-splash-screen", { image: "./assets/splash.png", imageWidth: 180, backgroundColor: "#0d2329" }],
    ["expo-notifications", { icon: "./assets/notification.png", color: "#f4b63f" }],
  ],
  extra: projectId ? { eas: { projectId } } : {},
}
export default config
