import { defineConfig, devices } from "@playwright/test"

const python = process.env.PYTHON ?? "../.venv/bin/python"
const database = process.env.E2E_DATABASE_URL ?? "sqlite:////tmp/jarvis-e2e.db"
const env = {
  ENVIRONMENT: "development", DATABASE_URL: database, PUBLIC_URL: "http://localhost:8100",
  LLM_PROVIDER: "custom", LLM_BASE_URL: "http://127.0.0.1:9100/v1", LLM_MODEL: "stub", LLM_VISION_MODEL: "stub-sees",
  STT_PROVIDER: "groq", STT_MODEL: "unused", STT_API_KEY: "unused",
  REGISTRATIONS_PER_HOUR: "1000",
  ADMIN_EMAIL: "owner@example.com", ADMIN_PASSWORD: "owner password 123",
}

// Runs the built web app, the real backend and a scripted language model.
export default defineConfig({
  testDir: "e2e",
  timeout: 40000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://localhost:8100", trace: "retain-on-failure", permissions: ["clipboard-write"],
    launchOptions: { executablePath: process.env.CHROMIUM_PATH, args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] }, testMatch: /journey/ },
  ],
  webServer: [
    { command: `${python} -m uvicorn tests.stub_llm:app --port 9100`, cwd: "../backend", url: "http://127.0.0.1:9100/docs" },
    {
      command: `rm -f /tmp/jarvis-e2e.db* && ${python} -m alembic upgrade head && ${python} -m uvicorn app.main:app --port 8100`,
      cwd: "../backend", url: "http://127.0.0.1:8100/api/health", env,
    },
  ],
})
