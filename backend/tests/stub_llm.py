"""A stand-in language model for end-to-end tests. Never part of a deployment.

Speaks the OpenAI streaming format and follows a few fixed rules, so browser tests can exercise the
real server, tools and database without an API key. Run: uvicorn tests.stub_llm:app --port 9100
"""

import asyncio
import json
import re
from datetime import datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()


def decide(messages):
    last = messages[-1]
    if last["role"] == "tool":
        data = json.loads(last["content"])
        if data["status"] == "needs_confirmation":
            return "Approve it on the card and I'll take care of it."
        if data["status"] == "failed":
            return "That didn't work: " + data["result"]
        if data["result"].startswith("["):
            items = json.loads(data["result"])
            if items and "file" in items[0]:
                hit = items[0]
                return f"From **{hit['file']}**, page {hit['page']}: {hit['text'][:200]}"
            wanted = next(m["content"] for m in reversed(messages) if m["role"] == "user")
            if wanted.lower().startswith("delete") and items:
                return ("delete_task", {"id": items[0]["id"], "title": items[0]["title"]})
        return "That's done."
    text = last["content"]
    if isinstance(text, list):
        photos = sum(part["type"] == "image_url" for part in text)
        return f"I can see {photos} photo{'s' if photos != 1 else ''}."
    if "\nText of " in text:
        return "The file begins: " + text.split(":\n", 1)[1][:60]
    if m := re.match(r"remind me to (.+)", text, re.I):
        at = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT09:00")
        return ("create_reminder", {"text": m[1], "remind_at": at})
    if m := re.match(r"add a task to (.+)", text, re.I):
        return ("create_task", {"title": m[1]})
    if text.lower().startswith("delete"):
        return ("list_tasks", {})
    if m := re.match(r"what do my files say about (.+)", text, re.I):
        return ("search_documents", {"query": m[1]})
    if m := re.match(r"find files named (.+)", text, re.I):
        return ("desktop_find_files", {"name": m[1]})
    if "long story" in text:
        return "word " * 400
    if "my name" in text:
        name = re.search(r"assistant of (.+)\.", messages[0]["content"])[1]
        return f"Your name is {name}."
    return f"You said: {text}"


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    answer = decide(body["messages"])

    async def stream():
        def line(delta):
            return f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n"

        if isinstance(answer, tuple):
            call = {"name": answer[0], "arguments": json.dumps(answer[1])}
            yield line({"tool_calls": [{"index": 0, "id": "call_1", "function": call}]})
        else:
            for word in re.findall(r"\S+\s*", answer):
                yield line({"content": word})
                await asyncio.sleep(0.02)
        yield f"data: {json.dumps({'choices': [], 'usage': {'prompt_tokens': 50, 'completion_tokens': 9}})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
