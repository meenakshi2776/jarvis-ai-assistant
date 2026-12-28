import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router"
import { Providers, useSession } from "./app"
import "./index.css"
import { AdminPage } from "./pages/admin"
import { ChatPage } from "./pages/chat"
import { DocumentsPage } from "./pages/documents"
import { HomePage } from "./pages/home"
import { SettingsPage } from "./pages/settings"
import { TasksPage } from "./pages/tasks"
import { ConnectGooglePage, ForgotPage, PrivacyPage, ResetPage, VerifyPage, WelcomePage } from "./pages/welcome"
import { Shell } from "./ui/shell"

export function App() {
  const { me, loading, offline } = useSession()
  const location = useLocation()
  if (loading) return <p className="grid h-dvh place-items-center text-soft" role="status">Opening JARVIS</p>
  if (offline && !me) return (
    <main className="mx-auto grid h-dvh max-w-md place-content-center gap-4 px-4">
      <h1 className="text-3xl">The server can't be reached</h1>
      <p className="text-soft">Check your connection. If the service has been idle, it can take up to a minute to start.</p>
      <button className="btn btn-main w-fit" onClick={() => window.location.reload()}>Try again</button>
    </main>
  )
  return (
    <Routes>
      <Route path="/privacy" element={<PrivacyPage />} />
      <Route path="/verify" element={<VerifyPage />} />
      <Route path="/reset" element={<ResetPage />} />
      {me ? (
        <Route element={<Shell />}>
          <Route path="/" element={<HomePage />} />
          <Route path="/chat/:id?" element={<ChatPage />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/settings/:tab?" element={<SettingsPage />} />
          <Route path="/connect/google" element={<ConnectGooglePage />} />
          {me.role === "admin" && <Route path="/admin/:tab?" element={<AdminPage />} />}
          <Route path="/login" element={<Navigate to={(location.state as { from?: string } | null)?.from ?? "/"} replace />} />
          <Route path="*" element={<div className="p-8"><h1 className="text-3xl">Page not found</h1><Link to="/" className="btn btn-main mt-4">Go home</Link></div>} />
        </Route>
      ) : (
        <>
          <Route path="/" element={<WelcomePage mode="register" />} />
          <Route path="/login" element={<WelcomePage mode="login" />} />
          <Route path="/forgot" element={<ForgotPage />} />
          <Route path="*" element={<Navigate to="/login" state={{ from: location.pathname }} replace />} />
        </>
      )}
    </Routes>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><Providers><App /></Providers></BrowserRouter></StrictMode>,
)
