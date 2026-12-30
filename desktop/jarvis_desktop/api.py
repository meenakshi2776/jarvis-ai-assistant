import json
import threading
import time

import httpx
import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "JARVIS AI"


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class TokenStore:
    """Windows Credential Manager, through keyring."""

    def __init__(self, server: str):
        self.server = server

    def read(self) -> str | None:
        try:
            return keyring.get_password(SERVICE, self.server)
        except KeyringError:
            return None

    def write(self, token: str | None) -> None:
        try:
            if token:
                keyring.set_password(SERVICE, self.server, token)
            else:
                keyring.delete_password(SERVICE, self.server)
        except PasswordDeleteError:
            pass
        except KeyringError:
            pass  # stay signed in for this run only


class Api:
    """Blocking client. Called from worker threads."""

    def __init__(self, server: str, store=None, transport=None):
        self.server = server.rstrip("/")
        self.store = store or TokenStore(self.server)
        self.http = httpx.Client(
            base_url=self.server, timeout=60, headers={"X-Client": "desktop"}, transport=transport
        )
        self.token, self.expires = "", 0.0
        self.refresh_token = self.store.read()
        self.lock = threading.Lock()

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return self.http.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise ApiError("The server can't be reached. Check your connection.") from None

    @staticmethod
    def _check(response: httpx.Response) -> httpx.Response:
        if response.is_success:
            return response
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        message = detail if isinstance(detail, str) else "Something went wrong. Try again."
        raise ApiError(message, response.status_code)

    def _accept(self, response: httpx.Response) -> None:
        data = self._check(response).json()
        self.token = data["access_token"]
        self.expires = time.monotonic() + data["expires_in"] - 30
        self.refresh_token = data["refresh_token"]
        self.store.write(self.refresh_token)

    def login(self, email: str, password: str) -> None:
        body = {"email": email, "password": password}
        self._accept(self._send("POST", "/api/auth/login", json=body))

    def access_token(self) -> str:
        with self.lock:  # each refresh token works once
            if self.token and time.monotonic() < self.expires:
                return self.token
            if not self.refresh_token:
                raise ApiError("Sign in to continue.", 401)
            body = {"refresh_token": self.refresh_token}
            response = self._send("POST", "/api/auth/refresh", json=body)
            if response.status_code == 401:
                self.forget()
            self._accept(response)
            return self.token

    def forget(self) -> None:
        self.token, self.refresh_token = "", None
        self.store.write(None)

    def call(self, method: str, path: str, raw=False, **kwargs):
        headers = {"Authorization": f"Bearer {self.access_token()}"}
        response = self._check(self._send(method, path, headers=headers, **kwargs))
        if raw:
            return response.content
        return json.loads(response.content) if response.content else None

    def get(self, path: str):
        return self.call("GET", path)

    def logout(self) -> None:
        try:
            self.call("POST", "/api/auth/logout")
        except ApiError:
            pass
        self.forget()
