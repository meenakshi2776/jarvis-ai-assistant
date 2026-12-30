# Mobile apps

Android and iOS share the Expo project in `mobile/`.

## Development

```bash
cd mobile
npm install
EXPO_PUBLIC_API_URL=https://<address> npx expo run:android   # needs Android Studio
EXPO_PUBLIC_API_URL=https://<address> npx expo run:ios       # needs a Mac with Xcode
```

For a backend on your own computer, use its network address and start uvicorn with `--host 0.0.0.0`.

## An Android file to install

Run the `Build apps` workflow on GitHub, or locally:

```bash
npx expo prebuild --platform android
cd android && EXPO_PUBLIC_API_URL=https://<address> ./gradlew assembleRelease
```

The APK is in `android/app/build/outputs/apk/release/`. It is signed with a debug key, which is fine for
installing directly after allowing installs from that source. Google Play does not accept it.

## Store builds

1. Create an Expo account and run `npx eas-cli init`. Set `EAS_PROJECT_ID` to the ID it prints.
2. Run `npx eas-cli env:create --name EXPO_PUBLIC_API_URL --value https://<address> --environment production`.
3. Run `npx eas-cli build --platform android --profile production`, or `--platform ios`. EAS creates and keeps
   the signing keys. iOS needs a paid Apple Developer account. The build runs on Expo's Macs, so you do not
   need one.
4. For push notifications from the server, add Firebase credentials for Android with `npx eas-cli credentials`.
   Without them, phones schedule known reminders themselves.
5. Run `npx eas-cli submit --platform android`, or `--platform ios`.

Google Play needs a developer account (one-time fee) and, for new personal accounts, a closed test before
release. Apple charges yearly.

## Store listing

- **Name:** JARVIS AI. The name is associated with a film character, so a store may reject it. Have an
  alternative ready. To rename, change `name` in `app.config.ts`.
- **Identifier:** `io.github.meenakshi2776.jarvis`. It cannot change after the first release.
- **Category:** Productivity
- **Short description:** Talk to an assistant that keeps your tasks, reminders and files in step.
- **Full description:** JARVIS AI is a personal assistant you can talk to. Ask it to set a reminder, add a
  task, check the weather or find something in your documents. What you do on your phone appears on the web
  and on your PC. Anything that deletes or sends something waits for your approval. You decide what it
  remembers, and you can delete your account and data in the app.
- **Privacy policy:** `https://<address>/privacy`
- **Account deletion address:** `https://<address>/settings/account`
- **Data collected:** name, email address, messages, photos and files, voice recordings (processed, not stored), and
  usage counts. Linked to the account, not used for tracking or advertising, encrypted in transit, and
  deletable by the user.
- **Permissions:** the camera when taking a photo to attach, the microphone while the talk button is in use, notifications, and exact alarms for
  reminders.
- **AI content:** answers are generated. State this in the listing and complete each store's AI and content
  rating questions. Google Play expects a way to report offensive AI answers in the app. That is not built
  yet, and must be added before submission.

Icons and splash images are in `mobile/assets`. Take store screenshots on a real device.

## Platform limits

- Nothing listens in the background, on either system.
- Recent Android versions may deliver reminders some minutes late unless the person allows exact alarms.
- iOS allows 64 scheduled notifications, so the app schedules the next 60.
