# API

Interactive documentation is served at `/api/docs`, and the schema at `/api/openapi.json`.

Send `Authorization: Bearer <access token>`. Access tokens last 15 minutes. Browsers renew them with a
cookie. Native apps send `X-Client: mobile` or `desktop`, receive a refresh token in the body, and must store
the new one after every `POST /api/auth/refresh`. Errors have the form `{"detail": "..."}` with wording that
can be shown to people.

| Area | Endpoints |
|---|---|
| Accounts | `/api/auth/register`, `login`, `refresh`, `logout`, `verify`, `forgot`, `reset`, `password`, `sessions` |
| Profile | `/api/me` with `profile`, `assistant`, `notifications`, `today`, `usage`, `export`, `delete` |
| Chat | `POST /api/chat`, `/api/conversations`, `/api/activity`, `/api/activity/{id}/decision` |
| Data | `/api/tasks`, `/api/reminders`, `/api/memories`, `/api/documents`, `/api/notifications`, `/api/push` |
| Services | `/api/integrations`, `/api/voice/status`, `/api/voice/transcribe` |
| Administration | `/api/admin/stats`, `health`, `users`, `settings`, `errors`, `audit` |
| Status | `/api/health`, `/api/public` |

## WebSocket `/api/ws`

The first message must be `{"type": "auth", "token": "...", "client": "web"}`. The server answers
`{"type": "ready"}`.

| Client sends | Meaning |
|---|---|
| `{"type": "chat", "text": "...", "conversation_id": null, "attachments": []}` | Ask. Attachments are IDs from `POST /api/documents` |
| `{"type": "chat.cancel"}` | Stop the answer |
| `{"type": "desktop.result", "id": "...", "ok": true, "result": ...}` | Outcome of a local action |
| `{"type": "ping"}` | Keep the connection open |

| Server sends | Meaning |
|---|---|
| `chat.started`, `chat.delta`, `chat.tool` | Progress |
| `chat.done`, `chat.stopped`, `chat.error` | End of a turn |
| `changed` with `entities` | Records changed; fetch them again |
| `desktop.action` | Asks the Windows app to act |
