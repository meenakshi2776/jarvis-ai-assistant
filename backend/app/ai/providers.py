"""Language model providers behind one streaming interface.

Conversations are passed in a neutral form and each provider translates them:

    {"role": "user", "content": str, "images": [base64 JPEG, ...]}
    {"role": "assistant", "content": str, "tool_calls": [ToolCall, ...]}
    {"role": "tool", "id": str, "content": str}

To add a provider with an OpenAI-compatible API, add a line to OPENAI_COMPATIBLE. For any other
API, write a class with a `stream` method and return it from `build`.
"""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

OPENAI_COMPATIBLE = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
}
PROVIDERS = [*OPENAI_COMPATIBLE, "anthropic"]


class ProviderError(RuntimeError):
    """The message is safe to show to the user."""

    def __init__(self, message: str, status: int = 0, retry_after: float = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after  # seconds the provider asked us to wait, if it said


class ThinkingFilter:
    """Removes a leading <think>…</think> block that some open models write before their answer."""

    START, END = "<think>", "</think>"

    def __init__(self):
        self.held, self.state = "", "start"

    def feed(self, text: str) -> str:
        if self.state == "done":
            return text
        self.held += text
        if self.state == "start":
            seen = self.held.lstrip()
            if len(seen) < len(self.START) and self.START.startswith(seen):
                return ""
            if not seen.startswith(self.START):
                self.state = "done"
                return self.held
            self.state = "thinking"
        if self.END not in self.held:
            return ""
        self.state = "done"
        return self.held.split(self.END, 1)[1].lstrip()

    def rest(self) -> str:
        return self.held if self.state == "start" else ""


@dataclass
class TextDelta:
    text: str


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON as written by the model; validated by the registry


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int


Event = TextDelta | ToolCall | Usage


def _seconds(value: str | None) -> float:
    try:
        return max(0.0, float(value or 0))
    except ValueError:
        return 0.0


def _raise_for(status: int, retry_after: float = 0) -> None:
    if status < 400:
        return
    if status in (401, 403):
        raise ProviderError("The AI provider rejected the API key. Check it in Settings.")
    if status == 404:
        raise ProviderError("The AI provider does not know that model. Check the model name.")
    if status == 429:
        raise ProviderError(
            "The AI provider's usage limit was reached. Try again in a few minutes. If it keeps "
            "happening, the daily limit may be used up.",
            status,
            retry_after,
        )
    if status >= 500:
        raise ProviderError("The AI provider is having problems. Try again shortly.")
    if status == 413:
        raise ProviderError(
            "That is too much at once for the AI provider. Send fewer files, or start a new "
            "conversation.",
            status,
        )
    raise ProviderError(f"The AI provider refused the request ({status}).", status)


async def _sse(client: httpx.AsyncClient, url: str, **kwargs) -> AsyncIterator[dict]:
    try:
        async with client.stream("POST", url, **kwargs) as response:
            _raise_for(response.status_code, _seconds(response.headers.get("retry-after")))
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if data and data != "[DONE]":
                        yield json.loads(data)
    except httpx.TimeoutException as exc:
        raise ProviderError("The AI provider took too long to answer. Try again.") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("The AI provider could not be reached. Try again.") from exc
    except json.JSONDecodeError as exc:
        raise ProviderError("The AI provider sent an unreadable answer. Try again.") from exc


class OpenAICompatible:
    def __init__(self, base_url, api_key, model, timeout, transport=None, photo_temperature=None):
        self.photo_temperature = photo_temperature
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key, self.model = api_key, model
        self.timeout, self.transport = timeout, transport

    @staticmethod
    def _messages(system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["id"], "content": m["content"]})
            elif m.get("tool_calls"):
                calls = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.arguments or "{}"},
                    }
                    for c in m["tool_calls"]
                ]
                out.append(
                    {"role": "assistant", "content": m["content"] or None, "tool_calls": calls}
                )
            elif m.get("images"):
                parts = [{"type": "text", "text": m["content"]}] if m["content"] else []
                parts += [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}
                    for data in m["images"]
                ]
                out.append({"role": m["role"], "content": parts})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    async def stream(self, system, messages, tools) -> AsyncIterator[Event]:
        body = {
            "model": self.model,
            "messages": self._messages(system, messages),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.photo_temperature is not None and any(m.get("images") for m in messages):
            body["temperature"] = self.photo_temperature
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["schema"],
                    },
                }
                for t in tools
            ]
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        calls: dict[int, ToolCall] = {}
        usage = None
        thinking = ThinkingFilter()
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            async for data in _sse(client, self.url, headers=headers, json=body):
                if data.get("error"):
                    raise ProviderError("The AI provider reported an error. Try again.")
                if data.get("usage"):
                    usage = Usage(
                        data["usage"].get("prompt_tokens") or 0,
                        data["usage"].get("completion_tokens") or 0,
                    )
                for choice in data.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content") and (shown := thinking.feed(delta["content"])):
                        yield TextDelta(shown)
                    for position, part in enumerate(delta.get("tool_calls") or []):
                        index = part.get("index")
                        index = position if index is None else index
                        call = calls.setdefault(index, ToolCall("", "", ""))
                        call.id = part.get("id") or call.id
                        fn = part.get("function") or {}
                        call.name += fn.get("name") or ""
                        call.arguments += fn.get("arguments") or ""
        if left := thinking.rest():
            yield TextDelta(left)
        for index, call in sorted(calls.items()):
            call.id = call.id or f"call_{index}"
            yield call
        if usage:
            yield usage


class Anthropic:
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key, model, timeout, transport=None):
        self.api_key, self.model = api_key, model
        self.timeout, self.transport = timeout, transport

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "tool":
                role = "user"
                blocks = [{"type": "tool_result", "tool_use_id": m["id"], "content": m["content"]}]
            else:
                role = m["role"]
                blocks = [{"type": "text", "text": m["content"]}] if m["content"] else []
                for data in m.get("images") or []:
                    source = {"type": "base64", "media_type": "image/jpeg", "data": data}
                    blocks.append({"type": "image", "source": source})
                for c in m.get("tool_calls") or []:
                    try:
                        arguments = json.loads(c.arguments or "{}")
                    except json.JSONDecodeError:
                        arguments = {}
                    blocks.append(
                        {"type": "tool_use", "id": c.id, "name": c.name, "input": arguments}
                    )
            if out and out[-1]["role"] == role:
                out[-1]["content"] += blocks
            elif blocks:
                out.append({"role": role, "content": blocks})
        return out

    async def stream(self, system, messages, tools) -> AsyncIterator[Event]:
        body = {
            "model": self.model,
            "max_tokens": 4096,
            "system": system,
            "messages": self._messages(messages),
            "stream": True,
        }
        if tools:
            body["tools"] = [
                {"name": t["name"], "description": t["description"], "input_schema": t["schema"]}
                for t in tools
            ]
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        calls: dict[int, ToolCall] = {}
        spent = Usage(0, 0)
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            async for data in _sse(client, self.URL, headers=headers, json=body):
                kind = data.get("type")
                if kind == "error":
                    raise ProviderError("The AI provider reported an error. Try again.")
                if kind == "message_start":
                    spent.input_tokens = data["message"]["usage"].get("input_tokens", 0)
                elif kind == "message_delta":
                    spent.output_tokens = data.get("usage", {}).get("output_tokens", 0)
                elif kind == "content_block_start" and data["content_block"]["type"] == "tool_use":
                    block = data["content_block"]
                    calls[data["index"]] = ToolCall(block["id"], block["name"], "")
                elif kind == "content_block_delta":
                    delta = data["delta"]
                    if delta["type"] == "text_delta":
                        yield TextDelta(delta["text"])
                    elif delta["type"] == "input_json_delta":
                        calls[data["index"]].arguments += delta["partial_json"]
        for _, call in sorted(calls.items()):
            yield call
        yield spent


def build(provider, api_key, model, base_url="", timeout: float = 60):
    if not model:
        raise ProviderError("No AI model is configured.")
    if provider == "anthropic":
        return Anthropic(api_key, model, timeout)
    if provider in OPENAI_COMPATIBLE:
        # Less random wording means fewer invented details. Only for providers known to accept it,
        # because some models refuse any value but their default.
        calm = 0.2 if provider in ("groq", "gemini") else None
        return OpenAICompatible(
            OPENAI_COMPATIBLE[provider], api_key, model, timeout, photo_temperature=calm
        )
    if provider == "custom" and base_url:
        return OpenAICompatible(base_url, api_key, model, timeout)
    raise ProviderError("No AI provider is configured.")
