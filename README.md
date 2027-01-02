# JARVIS AI

A personal assistant you can talk to, on the web, Android, iOS and Windows. It sets reminders, keeps
tasks, answers questions about your documents, looks things up, and stays in step across devices.

Built and owned by **Meenakshi Singanamala** ([@meenakshi2776](https://github.com/meenakshi2776)).

![The home screen, with the day shown as a ring around the talk button](docs/screenshots/home.png)

**Live site:** https://jarvis-ai-assistant-76u9.onrender.com (free hosting, so the first visit can take up to a
minute). To run your own, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## What it does

- **Conversation.** Streaming answers, history, search, renaming, stopping an answer part way, and
  summaries that keep long conversations within the model's limits.
- **Photos and files.** Attach up to 5 to a message: photos, PDF, Word, Excel, PowerPoint, text or CSV.
  Paste a screenshot, drop files in, or take a photo on a phone.
- **Exact figures.** Totals, averages and rankings from CSV and Excel files are calculated, not guessed.
- **Voice.** Tap or hold to talk, spoken replies, choice of voice, speed and language. The Windows app
  can also listen for "Hey Jarvis".
- **Actions.** Reminders, tasks, daily briefing, weather, news, currency, Wikipedia, web search, reading
  web pages, searching your documents, Gmail and Google Calendar.
- **Approval first.** Deleting, sending email and adding calendar events wait on a card until you approve.
  The card shows the real item, not the model's description of it.
- **Your own assistant.** Name, greeting, personality, tone, answer length, language and voice. Memory can
  be read, edited, cleared or turned off.
- **On your PC.** The Windows app can open listed applications, websites and documents, search file names,
  read system information and use the clipboard, each set to ask, allow or off.
- **Administration.** Usage, service health, accounts, limits and logs, without access to private content.

| | |
|---|---|
| ![Chat with an approval card](docs/screenshots/chat.png) | ![Chat with a photo and a file](docs/screenshots/attachments.png) |
| ![Tasks and reminders](docs/screenshots/tasks.png) | ![Light theme](docs/screenshots/home-light.png) |
| ![Windows app](docs/screenshots/desktop-chat.png) | ![Permissions in the Windows app](docs/screenshots/desktop-computer.png) |

<p>
<img src="docs/screenshots/mobile-home.png" width="230" alt="Mobile home screen">
<img src="docs/screenshots/mobile-chat.png" width="230" alt="Mobile chat">
<img src="docs/screenshots/mobile-tasks.png" width="230" alt="Mobile tasks">
</p>

The screenshots use sample data and a scripted test model. The mobile ones were taken in a browser
preview of the mobile app, and the desktop one on Linux.

## Get the apps

- **Windows and Android:** [download the latest release](https://github.com/meenakshi2776/jarvis-ai-assistant/releases/latest)
- **iPhone:** open the site in Safari, then Share, Add to Home Screen

## How it is built

| Part | Technology |
|---|---|
| `backend/` | Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL (SQLite for local work), WebSockets |
| `web/` | React, TypeScript, Vite, Tailwind CSS |
| `mobile/` | React Native, Expo, Expo Router, TypeScript |
| `desktop/` | Python, PySide6 |
| `shared/` | API client and chat logic used by both the web and mobile apps |

The backend serves the web app too, so one service and one database run the whole product.
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

About 200 automated tests run on every push, including browser tests against the real backend and attempts to reach
another account's data. [docs/STATUS.md](docs/STATUS.md) lists what has and has not been tried with real services.

## Run it locally

You need Python 3.12 or newer and Node 22.

```bash
git clone https://github.com/meenakshi2776/jarvis-ai-assistant
cd jarvis-ai-assistant

# Backend
python -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt     # Windows: .venv\Scripts\pip
cp .env.example backend/.env                              # then set the LLM_ values
cd backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m uvicorn app.main:app --reload

# Web, in a second terminal
cd web
npm install
npm run dev                                               # http://localhost:5173
```

With Docker, `docker compose up --build` starts everything at http://localhost:8000.

Chat needs a language model. Set `LLM_PROVIDER`, `LLM_API_KEY` and `LLM_MODEL` in `backend/.env`, or add a
key in the app under Settings, Connections. Supported providers: OpenAI, Groq, Google Gemini, OpenRouter,
Anthropic, and any server with an OpenAI-compatible API.

## More

- [Architecture and database](docs/ARCHITECTURE.md)
- [API](docs/API.md) (interactive documentation runs at `/api/docs`)
- [Configuration and deployment](docs/DEPLOYMENT.md)
- [Mobile builds and store submission](docs/MOBILE.md)
- [Windows app](docs/DESKTOP.md)
- [Security and privacy](docs/SECURITY.md)
- [Tests and what has been verified](docs/STATUS.md)

## Current limits

- iOS and Android listen only while the app is open and you press the button. "Hey Jarvis" works only in
  the Windows app.
- Voice on phones and Windows needs a speech recognition key on the server. Chrome, Edge and Safari use
  their own recogniser.
- Document search matches words, not meaning. Scanned PDFs are refused, but photos of pages work.
- On a free AI plan, long documents are summarised from their opening and the parts that are looked up.
- Photos need a model that accepts images. A photo is sent again only for the next few messages.
- The server must run as a single process, because live connections and request limits are kept in memory.
- Google has to verify the app before people outside a list of test users can connect Gmail.

## Next

- Search documents by meaning, with embeddings
- A shared store such as Redis, so the server can run as several instances
- On-device speech recognition on phones

## License

[MIT](LICENSE). The optional "Hey Jarvis" model is downloaded separately and is licensed for
non-commercial use. "JARVIS" is also the name of a well-known fictional character, so check trademark
rules before publishing under this name in an app store.
