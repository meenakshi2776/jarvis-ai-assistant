# Architecture

```mermaid
flowchart LR
  web[Web app] --> api
  mobile[Android and iOS] --> api
  desktop[Windows app] --> api
  desktop --- agent[Local agent]
  subgraph server[One service]
    api[REST and WebSocket] --> engine[Chat engine]
    engine --> tools[Tool registry]
    scheduler[Reminder scheduler]
  end
  engine --> llm[Language model]
  tools --> info[Weather, news, search, Google]
  api --> db[(PostgreSQL)]
  tools --> db
  scheduler --> db
```

## Decisions

**The backend serves the web app.** Free hosting domains count as separate sites, and browsers block
cookies between them. One origin lets the web session live in an `HttpOnly`, `SameSite=Strict` cookie.

**No Redis.** One small instance needs no shared cache. Request limits (`app/limits.py`) and live
connections (`app/services/hub.py`) are in memory. Daily usage and everything durable is in the database.

**Files are stored in PostgreSQL.** Free hosts wipe their disks on restart. Each person has 50 MB. For
larger use, move `Document.data` to object storage.

**Passages are ranked with BM25.** It runs on a small CPU with no model or key. The limitation is that it
matches words rather than meaning.

## A chat turn

1. A client sends `chat` over the WebSocket. Phones, browsers and the Windows app use the same messages.
2. `app/ai/engine.py` builds the prompt from the person's settings, memories, conversation summary and
   recent messages, and offers only the tools available to that person and device.
3. The provider (`app/ai/providers.py`) streams text and tool requests in a common format.
4. Each tool request is checked against its argument model, recorded, and then run, sent to the Windows app,
   or held for approval. The model receives the recorded outcome.
5. The answer is saved. If the person stops it, what was written so far is kept.

## Adding things

- **A model provider** with an OpenAI-compatible API is one line in `OPENAI_COMPATIBLE`. Others need a class
  with a `stream` method.
- **A tool** is a function with the `@tool` decorator in `app/tools/catalog.py`. Set `confirm=True` if it
  deletes, sends or publishes.

## Synchronisation

SQLAlchemy events notice every committed change to a person's records and send `changed` with the type of
record to that person's connected devices, which fetch it again. After a lost connection, clients refetch
everything they show. Phones also copy upcoming reminders into the system's own scheduler, so those arrive
without a network.

## Database

Every table with personal data has a `user_id` that cascades on delete. A test fails if a new table does not.

| Table | Holds |
|---|---|
| `users`, `user_profiles`, `assistant_settings`, `notification_preferences` | Account and settings |
| `auth_sessions`, `email_tokens` | Hashed refresh tokens and email links |
| `conversations`, `messages`, `memories` | Conversation and memory |
| `tasks`, `reminders`, `notifications`, `push_subscriptions` | Planning and alerts |
| `documents`, `document_chunks` | Files and their passages |
| `integrations` | Encrypted Google tokens and personal AI keys |
| `tool_executions` | What the assistant did, and actions awaiting approval |
| `usage_statistics` | Daily counts |
| `audit_logs`, `error_logs`, `app_settings` | Administration |

Change models, then run `python -m alembic revision --autogenerate -m "what changed"` in `backend/` and
review the result.
