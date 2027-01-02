#!/usr/bin/env bash
# Installs the release APK on a running emulator and checks that the real app opens and responds.
set -euo pipefail
APK=$1
APP=io.github.meenakshi2776.jarvis

screen() { adb exec-out uiautomator dump /dev/tty 2>/dev/null | grep -oE '(text|content-desc)="[^"]+"' | sed -E 's/^[^"]*"//; s/"$//' | sort -u; }
wait_for() {
  for _ in $(seq 1 40); do
    if screen | grep -qF -- "$1"; then echo "OK: found \"$1\""; return 0; fi
    sleep 3
  done
  echo "NOT FOUND: \"$1\". On the screen:"; screen || true
  adb logcat -d -t 400 AndroidRuntime:E ReactNativeJS:V ReactNative:E '*:S' | tail -60
  return 1
}
tap() {
  local bounds
  bounds=$(adb exec-out uiautomator dump /dev/tty 2>/dev/null | tr '>' '\n' | grep -F -- "\"$1\"" | grep -oE 'bounds="\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]"' | head -1)
  read -r x1 y1 x2 y2 <<< "$(echo "$bounds" | grep -oE '[0-9]+' | tr '\n' ' ')"
  adb shell input tap $(((x1 + x2) / 2)) $(((y1 + y2) / 2))
}

adb install "$APK"
adb logcat -c
adb shell monkey -p "$APP" -c android.intent.category.LAUNCHER 1 > /dev/null
wait_for "Say it once and it gets done."
wait_for "Create account"
tap "I already have an account"
wait_for "Welcome back"
tap "Create an account"
wait_for "Your name"
adb shell input keyevent KEYCODE_HOME
sleep 2
adb shell monkey -p "$APP" -c android.intent.category.LAUNCHER 1 > /dev/null
wait_for "Create account"
if adb logcat -d AndroidRuntime:E '*:S' | grep -q "Process: $APP"; then echo "The app crashed"; adb logcat -d AndroidRuntime:E '*:S' | tail -40; exit 1; fi
adb exec-out screencap -p > android-screen.png
echo "The app opened, moved between screens and returned from the background without crashing."
