import { useEffect, useRef, useState, type ReactNode } from "react"
import { Link, useNavigate, useSearchParams } from "react-router"
import { api, errorText, useSession, useToast } from "../app"
import { Field } from "../ui/kit"
import { Mark } from "../ui/shell"

export interface PublicInfo { registration_open: boolean; announcement: string; password_reset: boolean }

function Frame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center px-4 py-10">
      <Link to="/" className="mb-8 flex items-center gap-2.5 font-display text-xl font-semibold"><Mark /> JARVIS AI</Link>
      <h1 className="mb-6 text-3xl">{title}</h1>
      {children}
    </main>
  )
}

function useForm(work: (data: Record<string, string>) => Promise<unknown>) {
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  return {
    error, busy,
    onSubmit: async (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault()
      setBusy(true); setError("")
      try { await work(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>) }
      catch (err) { setError(errorText(err)) }
      finally { setBusy(false) }
    },
  }
}
const Problem = ({ text }: { text: string }) => text ? <p role="alert" className="rounded-md border border-danger px-3 py-2">{text}</p> : null

/** The first screen: what this is, next to the form for starting. */
export function WelcomePage({ mode }: { mode: "register" | "login" }) {
  const { enter } = useSession()
  const [info, setInfo] = useState<PublicInfo | null>(null)
  useEffect(() => { api.open<PublicInfo>("GET", "/api/public").then(setInfo, () => {}) }, [])
  const registering = mode === "register"
  const form = useForm(async (d) => {
    if (registering) await api.register(d.email, d.password, d.name)
    else await api.login(d.email, d.password)
    await enter()
  })
  return (
    <main className="mx-auto grid min-h-dvh max-w-6xl content-center gap-x-16 gap-y-10 px-4 py-10 md:grid-cols-[1.15fr_1fr] md:px-8">
      <div className="self-center">
        <p className="flex items-center gap-2.5 font-display text-xl font-semibold"><Mark /> JARVIS AI</p>
        <h1 className="mt-8 max-w-xl text-4xl md:text-6xl">Say it once and it gets done.</h1>
        <p className="mt-5 max-w-lg text-lg text-soft">
          A personal assistant you can talk to. It sets reminders, keeps your tasks, reads your documents
          and answers questions. What you do on one device appears on the others.
        </p>
        <p className="mt-4 max-w-lg text-soft">
          Anything that deletes, sends or adds to your calendar waits for your approval.
        </p>
      </div>
      <div className="self-center rounded-lg border border-line bg-panel p-6">
        <h2 className="mb-5 text-2xl">{registering ? "Create your account" : "Sign in"}</h2>
        {info?.announcement && <p className="mb-4 rounded-md bg-raised px-3 py-2">{info.announcement}</p>}
        {registering && info && !info.registration_open
          ? <p className="text-soft">New registrations are closed at the moment.</p>
          : (
            <form key={mode} className="space-y-4" onSubmit={form.onSubmit}>
              {registering && <Field label="Your name">{(id) => <input id={id} name="name" className="field" autoComplete="name" maxLength={80} required />}</Field>}
              <Field label="Email">{(id) => <input id={id} name="email" type="email" className="field" autoComplete="email" required />}</Field>
              <Field label="Password" hint={registering ? "At least 10 characters." : undefined}>
                {(id) => <input id={id} name="password" type="password" className="field" minLength={registering ? 10 : undefined} maxLength={128}
                  autoComplete={registering ? "new-password" : "current-password"} required />}
              </Field>
              <Problem text={form.error} />
              <button className="btn btn-main w-full" disabled={form.busy}>{registering ? "Create account" : "Sign in"}</button>
            </form>
          )}
        <p className="mt-5 text-soft">
          {registering ? "Already have an account? " : "New here? "}
          <Link className="font-semibold text-signal-text underline underline-offset-4" to={registering ? "/login" : "/"}>{registering ? "Sign in" : "Create an account"}</Link>
        </p>
        {!registering && info?.password_reset && <p className="mt-2"><Link className="text-signal-text underline underline-offset-4" to="/forgot">Forgot your password?</Link></p>}
        <p className="mt-2 text-sm text-soft"><Link className="underline underline-offset-4" to="/privacy">How your data is handled</Link></p>
      </div>
    </main>
  )
}

export function ForgotPage() {
  const [sent, setSent] = useState(false)
  const form = useForm(async (d) => { await api.open("POST", "/api/auth/forgot", { email: d.email }); setSent(true) })
  return (
    <Frame title="Reset your password">
      {sent ? <p>If that address has an account, a link is on its way. It works for one hour.</p> : (
        <form className="space-y-4" onSubmit={form.onSubmit}>
          <Field label="Email">{(id) => <input id={id} name="email" type="email" className="field" autoComplete="email" required />}</Field>
          <Problem text={form.error} />
          <button className="btn btn-main w-full" disabled={form.busy}>Send reset link</button>
        </form>
      )}
    </Frame>
  )
}

const linkToken = () => new URLSearchParams(location.hash.slice(1)).get("token") ?? ""

export function ResetPage() {
  const navigate = useNavigate()
  const toast = useToast()
  const [token] = useState(linkToken)
  const form = useForm(async (d) => {
    await api.open("POST", "/api/auth/reset", { token, password: d.password })
    toast("Password changed. Sign in with the new one.")
    void navigate("/login")
  })
  return (
    <Frame title="Choose a new password">
      <form className="space-y-4" onSubmit={form.onSubmit}>
        <Field label="New password" hint="At least 10 characters. This signs you out everywhere.">
          {(id) => <input id={id} name="password" type="password" className="field" minLength={10} maxLength={128} autoComplete="new-password" required />}
        </Field>
        <Problem text={form.error} />
        <button className="btn btn-main w-full" disabled={form.busy}>Change password</button>
      </form>
    </Frame>
  )
}

export function VerifyPage() {
  const [result, setResult] = useState("Confirming your address")
  const once = useRef(false)
  useEffect(() => {
    if (once.current) return
    once.current = true
    api.open("POST", "/api/auth/verify", { token: linkToken() })
      .then(() => setResult("Your email address is confirmed."), (e) => setResult(errorText(e)))
  }, [])
  return <Frame title="Email address"><p role="status">{result}</p><Link to="/" className="btn btn-main mt-6">Continue</Link></Frame>
}

/** Google returns here. The signed-in page finishes the connection, not Google's redirect itself. */
export function ConnectGooglePage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const toast = useToast()
  const [error, setError] = useState("")
  const once = useRef(false)
  useEffect(() => {
    if (once.current) return
    once.current = true
    const code = params.get("code"), state = params.get("state")
    if (!code || !state) return setError("Nothing was connected because permission was not given.")
    api.post<{ account: string }>("/api/integrations/google/complete", { code, state })
      .then((r) => { toast(`Connected ${r.account}`); void navigate("/settings/connections", { replace: true }) }, (e) => setError(errorText(e)))
  }, [params, navigate, toast])
  return (
    <Frame title="Connecting Google">
      {error ? <><Problem text={error} /><Link className="btn btn-main mt-6" to="/settings/connections">Back to settings</Link></> : <p role="status">This takes a moment.</p>}
    </Frame>
  )
}

export function PrivacyPage() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-12">
      <Link to="/" className="mb-8 flex items-center gap-2.5 font-display text-xl font-semibold"><Mark /> JARVIS AI</Link>
      <h1 className="text-4xl">How your data is handled</h1>
      <div className="mt-6 space-y-5 [&_h2]:pt-3 [&_h2]:text-xl">
        <h2>What is stored</h2>
        <p>Your account details, conversations, memories, tasks, reminders, uploaded files, settings, and a history of what the assistant did. Location and camera details are removed from photos. Passwords are stored only as Argon2 hashes. Connected account tokens and your own API key are encrypted.</p>
        <h2>Who receives it</h2>
        <p>To answer you, your message, attached photos and files, recent conversation, saved memories and any tool results are sent to the AI provider that this server, or your own API key, uses. Weather, currency, news, Wikipedia and web search requests go to those services without your name or email.</p>
        <p>Voice input uses your browser's or phone's own recogniser where there is one. In Chrome, that sends audio to Google. Otherwise the recording goes to the server's speech provider. This server does not keep recordings.</p>
        <h2>What the administrator can see</h2>
        <p>Email address, name, account status and usage counts. The administrator dashboard does not show conversations, memories, files or tokens. Someone who runs the server has access to its database, as with any hosted service.</p>
        <h2>Your control</h2>
        <p>You can edit or delete memories, delete conversations and files, disconnect accounts, download your data, and delete your account with everything in it from Settings. Deletion takes effect at once in the live database. Backups kept by the hosting provider expire on its own schedule.</p>
        <h2>Limits</h2>
        <p>Answers come from an AI model and can be wrong. Check anything important, and do not rely on reminders for medical or safety purposes.</p>
      </div>
    </main>
  )
}
