# Deployment

The whole product runs as one free Render web service with a free Neon PostgreSQL database. Other hosts
that run a Dockerfile work the same way.

## 1. Database

In Neon, create a project named `jarvis` in Singapore and copy its pooled connection string. Use a separate
project or database, not one that another app already uses.

## 2. Service

1. In Render, choose New, Blueprint, and pick this repository. Render reads `render.yaml`.
2. Enter the values it asks for:

| Variable | Value |
|---|---|
| `DATABASE_URL` | The Neon connection string |
| `PUBLIC_URL` | `https://<service name>.onrender.com`, with no slash at the end |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Your administrator account, with a password of 10 characters or more |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` | For example `groq`, your key, and a model ID with tool support from the provider's list |
| `LLM_VISION_MODEL` | A model at the same provider that accepts images, for messages with photos. For Groq, `qwen/qwen3.8-27b` |
| `STT_PROVIDER`, `STT_API_KEY`, `STT_MODEL` | Speech recognition for phones and Windows. A Groq or OpenAI key also works here, with one of that provider's transcription models |

Leave a value empty to turn that feature off. Database migrations run at every start.

If the final address differs from what you entered, correct `PUBLIC_URL` and redeploy. A wrong value stops
the live connection.

## 3. Check it

- `https://<address>/api/health` answers `{"status": "ok"}`.
- Sign in as the administrator. Admin, Service lists which features are configured.
- Register a second account, ask something, and set a reminder.
- After the first sign-in, remove `ADMIN_PASSWORD` from Render. The account stays.

## 4. Optional features

**Reminders while nobody is online.** The free Render plan sleeps after about 15 idle minutes, and nothing is
delivered while it sleeps. Phones still show reminders they already know about. For the rest, set the
repository variable `PUBLIC_URL` and the secret `TICK_SECRET` (copy the value Render generated) on GitHub.
The `Deliver reminders` workflow then wakes the server about every 10 minutes. This keeps the service awake
most of the time, which uses Render's monthly free hours. A paid instance is the dependable option.

**Browser push.** Run `npx web-push generate-vapid-keys` and set `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and
`VAPID_SUBJECT` (`mailto:` and your address).

**Email verification and password reset.** Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY` and `EMAIL_FROM` with
a domain you verified at Resend. SMTP is supported, but some free hosts block it. Without email, addresses
are not verified, and people who forget their password cannot reset it.

**Web search.** Set `TAVILY_API_KEY`. Weather, news, currency and Wikipedia work without a key.

**Gmail and Calendar.**
1. In Google Cloud, create a project and enable the Gmail API and Google Calendar API.
2. Configure the consent screen with the scopes `gmail.readonly`, `gmail.send` and `calendar.events`.
3. Create an OAuth client of type Web application with the redirect address `https://<address>/connect/google`.
4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

In testing mode only the test users you list can connect. Opening it to everyone requires Google's
verification, and the Gmail read permission also requires a security assessment.

## 5. App builds

Run the `Build apps` workflow. It builds for the address in `.github/workflows/apps.yml`, or for the GitHub
repository variable `PUBLIC_URL` when that is set. It
produces the Android APK and the Windows app. Push a tag such as `v1.0.0` to publish them as a release.

## Costs and limits

Requests are kept under `LLM_REQUEST_TOKENS` (6000), which suits free AI plans. Long documents are then shortened. On a
paid plan, raise it, for example to 30000, so that more of a document is read at once.

Free plans change, so check the current terms. A public service using your AI key can create costs.
`DAILY_MESSAGE_LIMIT` limits each person (100 by default), and Admin, Service can change the limit or close
registration. Set a spending limit at the AI provider as well.
