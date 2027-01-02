# What has been verified

Last updated 2 January 2027. Update this file when something on the untested list is tried.

## Automated tests

| Suite | Result | Covers |
|---|---|---|
| Backend, on SQLite and on PostgreSQL 16 | 138 passed | Accounts, sessions, isolation, chat, tools, approvals, limits, documents, scheduling, administration |
| Web units | 15 passed | API client, chat state, approval cards, safe rendering |
| Web in Chromium, against the real backend | 16 passed | Registration to finished task on desktop and phone sizes, sync between two devices, files, photos, voice, lost connection, administration |
| Mobile | 4 passed | Sign-in, navigation, streaming chat, refused microphone, notification planning |
| Windows app, on Linux and on GitHub's Windows machines | Passed | Local agent limits, voice handling, and the whole window against the real backend |

The tests use a scripted language model (`backend/tests/stub_llm.py`), not a real one. Outside services are
replaced by recorded-style answers. Voice tests use simulated sound or simulated recognition.

On 29 December 2026 all suites also passed on GitHub, where the container image was built and started.

The public deployment on Render was used on 29 December 2026: signing in, asking a real language model (Groq) for a
reminder, and receiving that reminder all worked. On 1 January 2027, photos, CSV summaries and voice on an iPhone
(from the Home Screen icon) were also used successfully. Photo answers can still contain mistakes.
On 2 January 2027 the packaged Windows app was installed and used on a Windows 11 PC.

Also checked: a production start on PostgreSQL from a clean install, Android and iOS JavaScript bundles, Android
project generation, and known vulnerabilities. None were found in the backend, web or Windows dependencies. The mobile
project has 7 reports in packages used by Expo and react-native-svg, waiting for updates there.

## Not tested yet

| What | How to test it |
|---|---|
| PDF, Word, Excel and PowerPoint with a real model | Attach each one in chat and check the answer against the file |
| Live weather, news, currency, Wikipedia and web search | Ask for each one on the deployed site |
| Gmail and Google Calendar | Follow the Google steps in DEPLOYMENT.md with a test account |
| Email verification and password reset messages | Set up Resend and register |
| Push notifications to browsers and phones | Set the VAPID keys, allow notifications and set a reminder |
| The Android app on a device | Run the `Build apps` workflow and install the APK |
| The iOS app | Needs an Apple Developer account and an EAS build |
| The wake phrase in the Windows app | Turn on “Hey Jarvis” in the app's Settings and say it |
| The `Deliver reminders` workflow | Set its variable and secret, then run it |
| Firefox, and Safari on a Mac | Open the site and repeat the main steps |
