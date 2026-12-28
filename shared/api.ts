/** HTTP client used by the web and mobile apps. */

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
  get offline() { return this.status === 0 }
}

/** Where the refresh token lives. Browsers keep it in an HttpOnly cookie, so they return null. */
export interface RefreshStore {
  read(): Promise<string | null>
  write(token: string | null): Promise<void>
}

interface Options {
  baseUrl: string
  client: "web" | "mobile"
  store: RefreshStore
  onSignedOut: () => void
}

interface Tokens { access_token: string; expires_in: number; refresh_token: string | null }
type Body = Record<string, unknown> | FormData

export class Api {
  private token = ""
  private expires = 0
  private refreshing: Promise<boolean> | null = null

  constructor(readonly options: Options) {}

  private async raw(method: string, path: string, body?: Body, token = this.token): Promise<Response> {
    const form = typeof FormData !== "undefined" && body instanceof FormData
    const headers: Record<string, string> = { "X-Client": this.options.client }
    if (token) headers.Authorization = `Bearer ${token}`
    if (body && !form) headers["Content-Type"] = "application/json"
    try {
      return await fetch(this.options.baseUrl + path, {
        method,
        headers,
        credentials: "include",
        body: form ? (body as FormData) : body ? JSON.stringify(body) : undefined,
      })
    } catch {
      throw new ApiError("You appear to be offline. Check your connection and try again.", 0)
    }
  }

  private static async fail(response: Response): Promise<never> {
    let detail = "Something went wrong. Try again."
    try {
      const data = await response.json()
      if (typeof data.detail === "string") detail = data.detail
    } catch { /* not JSON */ }
    throw new ApiError(detail, response.status)
  }

  private async accept(response: Response): Promise<void> {
    if (!response.ok) await Api.fail(response)
    const tokens = (await response.json()) as Tokens
    this.token = tokens.access_token
    this.expires = Date.now() + (tokens.expires_in - 30) * 1000
    if (tokens.refresh_token) await this.options.store.write(tokens.refresh_token)
  }

  /** Get a new access token. Returns false when the person has to sign in again. */
  refresh(): Promise<boolean> {
    // One refresh at a time: each refresh token works once.
    this.refreshing ??= (async () => {
      try {
        const stored = await this.options.store.read()
        if (this.options.client !== "web" && !stored) return false
        const response = await this.raw("POST", "/api/auth/refresh", { refresh_token: stored }, "")
        if (response.status === 401) {
          this.token = ""
          await this.options.store.write(null)
          return false
        }
        await this.accept(response)
        return true
      } finally {
        this.refreshing = null
      }
    })()
    return this.refreshing
  }

  async accessToken(): Promise<string | null> {
    if (this.token && Date.now() < this.expires) return this.token
    return (await this.refresh()) ? this.token : null
  }

  async response(method: string, path: string, body?: Body): Promise<Response> {
    if (!(await this.accessToken())) {
      this.options.onSignedOut()
      throw new ApiError("Your session has ended. Sign in again.", 401)
    }
    const response = await this.raw(method, path, body)
    if (response.status === 401) {
      this.token = ""
      this.options.onSignedOut()
    }
    if (!response.ok) await Api.fail(response)
    return response
  }

  private async json<T>(method: string, path: string, body?: Body): Promise<T> {
    const response = await this.response(method, path, body)
    return (response.status === 204 ? undefined : await response.json()) as T
  }

  get = <T>(path: string) => this.json<T>("GET", path)
  post = <T = void>(path: string, body?: Body) => this.json<T>("POST", path, body ?? {})
  put = <T = void>(path: string, body: Body) => this.json<T>("PUT", path, body)
  patch = <T = void>(path: string, body: Body) => this.json<T>("PATCH", path, body)
  delete = (path: string) => this.json<void>("DELETE", path)

  /** For pages that work without signing in. */
  async open<T>(method: "GET" | "POST", path: string, body?: Body): Promise<T> {
    const response = await this.raw(method, path, body, "")
    if (!response.ok) await Api.fail(response)
    return (response.status === 204 ? undefined : await response.json()) as T
  }

  async login(email: string, password: string) {
    await this.accept(await this.raw("POST", "/api/auth/login", { email, password }, ""))
  }

  async register(email: string, password: string, display_name: string) {
    let timezone = "UTC"
    try { timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" } catch { /* keep UTC */ }
    const body = { email, password, display_name, timezone }
    await this.accept(await this.raw("POST", "/api/auth/register", body, ""))
  }

  async logout() {
    try { await this.post("/api/auth/logout") } catch { /* signed out locally either way */ }
    this.token = ""
    await this.options.store.write(null)
  }
}
