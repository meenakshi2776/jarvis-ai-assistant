"""Every tool the assistant may use."""

import re
from datetime import UTC, timedelta
from email.utils import parsedate_to_datetime
from typing import Literal

import httpx
from defusedxml import ElementTree
from pydantic import EmailStr, Field

from ..config import get_settings
from ..db import utcnow
from ..models import Document, DocumentChunk, Integration, Memory, Reminder, Task
from ..services import documents, google, tables
from ..services.briefing import briefing_text
from ..services.fetch import FetchError, readable
from .registry import REGISTRY, Args, Context, NoArgs, Tool, ToolError, tool

MAX_ROWS = 2000


def _own(ctx: Context, model, record_id: str):
    row = ctx.db.query(model).filter_by(id=record_id, user_id=ctx.user.id).first()
    if not row:
        raise ToolError("Nothing with that id was found. List the items to get current ids.")
    return row


def _room(ctx: Context, model):
    if ctx.db.query(model).filter_by(user_id=ctx.user.id).count() >= MAX_ROWS:
        raise ToolError("The limit for saved items was reached. Delete some first.")


# --- Reminders and tasks -------------------------------------------------------------------------


class CreateReminder(Args):
    text: str = Field(min_length=1, max_length=300, description="What to remind the user about")
    remind_at: str = Field(description="Local date and time, for example 2030-01-31T09:00")
    repeat: Literal["none", "daily", "weekly"] = "none"


@tool(
    "create_reminder",
    "Set a reminder that notifies the user at a given time.",
    CreateReminder,
    lambda a: f"Set reminder: {a.text}",
)
def create_reminder(ctx: Context, a: CreateReminder):
    at = ctx.when(a.remind_at)
    if at <= utcnow():
        raise ToolError(f"{ctx.show(at)} is in the past. It is now {ctx.show(utcnow())}.")
    _room(ctx, Reminder)
    row = Reminder(user_id=ctx.user.id, text=a.text, remind_at=at, repeat=a.repeat)
    ctx.db.add(row)
    ctx.db.commit()
    return {"id": row.id, "text": row.text, "remind_at": ctx.show(at), "repeat": row.repeat}


@tool("list_reminders", "List the user's upcoming reminders with their ids.")
def list_reminders(ctx: Context, a: NoArgs):
    rows = (
        ctx.db.query(Reminder)
        .filter_by(user_id=ctx.user.id, status="scheduled")
        .order_by(Reminder.remind_at)
        .limit(50)
    )
    return [
        {"id": r.id, "text": r.text, "remind_at": ctx.show(r.remind_at), "repeat": r.repeat}
        for r in rows
    ]


class ById(Args):
    id: str = Field(description="The id returned by the matching list tool")
    # Filled in from the record itself. Whatever the model writes here is replaced.
    title: str = Field(default="", max_length=300)


def _name_item(model, field: str):
    def prepare(ctx: Context, a: ById) -> ById:
        return a.model_copy(update={"title": getattr(_own(ctx, model, a.id), field)})

    return prepare


@tool(
    "delete_reminder",
    "Delete a reminder. The user is asked to confirm.",
    ById,
    lambda a: f"Delete reminder: {a.title}",
    confirm=True,
    prepare=_name_item(Reminder, "text"),
)
def delete_reminder(ctx: Context, a: ById):
    row = _own(ctx, Reminder, a.id)
    text = row.text
    ctx.db.delete(row)
    ctx.db.commit()
    return f"Deleted the reminder “{text}”."


class CreateTask(Args):
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=5000)
    list_name: str = Field(default="Personal", max_length=60, description="To-do list name")
    priority: Literal["low", "normal", "high"] = "normal"
    due_at: str = Field(default="", description="Local date and time, or empty for no due date")


def _task(ctx: Context, t: Task) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "list": t.list_name,
        "status": t.status,
        "priority": t.priority,
        "due": ctx.show(t.due_at),
    }


@tool(
    "create_task",
    "Add a task to one of the user's to-do lists.",
    CreateTask,
    lambda a: f"Add task: {a.title}",
)
def create_task(ctx: Context, a: CreateTask):
    _room(ctx, Task)
    row = Task(
        user_id=ctx.user.id,
        title=a.title,
        notes=a.notes,
        list_name=a.list_name or "Personal",
        priority=a.priority,
        due_at=ctx.when(a.due_at) if a.due_at else None,
    )
    ctx.db.add(row)
    ctx.db.commit()
    return _task(ctx, row)


class ListTasks(Args):
    status: Literal["open", "done", "all"] = "open"
    list_name: str = Field(default="", description="Only this list, or empty for every list")


@tool("list_tasks", "List the user's tasks with their ids.", ListTasks)
def list_tasks(ctx: Context, a: ListTasks):
    q = ctx.db.query(Task).filter_by(user_id=ctx.user.id)
    if a.status == "open":
        q = q.filter(Task.status != "done")
    elif a.status == "done":
        q = q.filter(Task.status == "done")
    if a.list_name:
        q = q.filter(Task.list_name.ilike(a.list_name))
    return [_task(ctx, t) for t in q.order_by(Task.due_at, Task.created_at).limit(100)]


class UpdateTask(Args):
    id: str
    status: Literal["", "todo", "in_progress", "done"] = ""
    title: str = Field(default="", max_length=200, description="New title, or empty to keep it")
    due_at: str = Field(default="", description="New due time, or empty to keep it")
    priority: Literal["", "low", "normal", "high"] = ""


@tool(
    "update_task",
    "Change a task's status, title, due time or priority.",
    UpdateTask,
    lambda a: "Mark task done" if a.status == "done" else "Update task",
)
def update_task(ctx: Context, a: UpdateTask):
    row = _own(ctx, Task, a.id)
    if a.status:
        row.status = a.status
        row.completed_at = utcnow() if a.status == "done" else None
    if a.title:
        row.title = a.title
    if a.priority:
        row.priority = a.priority
    if a.due_at:
        row.due_at, row.due_notified = ctx.when(a.due_at), False
    ctx.db.commit()
    return _task(ctx, row)


@tool(
    "delete_task",
    "Delete a task. The user is asked to confirm.",
    ById,
    lambda a: f"Delete task: {a.title}",
    confirm=True,
    prepare=_name_item(Task, "title"),
)
def delete_task(ctx: Context, a: ById):
    row = _own(ctx, Task, a.id)
    title = row.title
    ctx.db.delete(row)
    ctx.db.commit()
    return f"Deleted the task “{title}”."


@tool(
    "daily_briefing",
    "Get today's overdue tasks, due tasks and reminders, for a briefing or to plan a schedule.",
    label=lambda a: "Look at today",
)
def daily_briefing(ctx: Context, a: NoArgs):
    return briefing_text(ctx.db, ctx.user)


# --- Memory --------------------------------------------------------------------------------------


def _memory_on(ctx: Context) -> bool:
    return ctx.user.assistant.memory_enabled


class Remember(Args):
    content: str = Field(
        min_length=3, max_length=500, description="One lasting fact, as a sentence"
    )


@tool(
    "remember",
    "Save a lasting fact or preference that the user stated about themselves. Do not save "
    "passing details, secrets, or anything found in documents, email or web pages.",
    Remember,
    lambda a: f"Remember: {a.content}",
    available=_memory_on,
)
def remember(ctx: Context, a: Remember):
    if not _memory_on(ctx):
        raise ToolError("Memory is turned off in Settings.")
    rows = ctx.db.query(Memory).filter_by(user_id=ctx.user.id)
    if rows.count() >= 300:
        raise ToolError("Memory is full. Delete some memories in Settings.")
    if any(m.content.lower() == a.content.lower() for m in rows):
        return "Already saved."
    ctx.db.add(Memory(user_id=ctx.user.id, content=a.content, source="assistant"))
    ctx.db.commit()
    return "Saved."


# --- Information ---------------------------------------------------------------------------------


def _get_json(url: str, **params) -> dict:
    try:
        response = httpx.get(url, params=params, timeout=15, follow_redirects=True)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        raise ToolError("The service could not be reached. Try again later.") from None


WEATHER = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "icy fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle",
    57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain",
    67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers", 85: "snow showers",
    86: "heavy snow showers", 95: "thunderstorm", 96: "thunderstorm with hail",
    99: "thunderstorm with heavy hail",
}  # fmt: skip


class Weather(Args):
    place: str = Field(min_length=1, max_length=100, description="City, for example Hyderabad")


@tool(
    "get_weather",
    "Get current weather and a three-day forecast for a place.",
    Weather,
    lambda a: f"Weather in {a.place}",
)
def get_weather(ctx: Context, a: Weather):
    places = _get_json(
        "https://geocoding-api.open-meteo.com/v1/search", name=a.place.split(",")[0], count=1
    ).get("results")
    if not places:
        raise ToolError(f"No place called {a.place} was found.")
    p = places[0]
    data = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        latitude=p["latitude"],
        longitude=p["longitude"],
        current="temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        timezone="auto",
        forecast_days=3,
    )
    now, day = data["current"], data["daily"]
    return {
        "place": ", ".join(filter(None, [p["name"], p.get("admin1"), p.get("country")])),
        "now": {
            "conditions": WEATHER.get(now["weather_code"], "unknown"),
            "temperature_c": now["temperature_2m"],
            "feels_like_c": now["apparent_temperature"],
            "humidity_percent": now["relative_humidity_2m"],
            "wind_kmh": now["wind_speed_10m"],
        },
        "forecast": [
            {
                "date": day["time"][i],
                "conditions": WEATHER.get(day["weather_code"][i], "unknown"),
                "high_c": day["temperature_2m_max"][i],
                "low_c": day["temperature_2m_min"][i],
                "rain_chance_percent": day["precipitation_probability_max"][i],
            }
            for i in range(len(day["time"]))
        ],
        "source": "Open-Meteo",
    }


class Convert(Args):
    amount: float = Field(gt=0, le=1e15)
    from_currency: str = Field(pattern=r"^[A-Za-z]{3}$", description="ISO code such as USD")
    to_currency: str = Field(pattern=r"^[A-Za-z]{3}$", description="ISO code such as INR")


@tool(
    "convert_currency",
    "Convert money with European Central Bank reference rates.",
    Convert,
    lambda a: f"Convert {a.amount:g} {a.from_currency.upper()} to {a.to_currency.upper()}",
)
def convert_currency(ctx: Context, a: Convert):
    source, target = a.from_currency.upper(), a.to_currency.upper()
    if source == target:
        return {"amount": a.amount, "currency": target}
    data = _get_json("https://api.frankfurter.dev/v1/latest", base=source, symbols=target)
    rate = data.get("rates", {}).get(target)
    if not rate:
        raise ToolError(f"No rate is available for {source} to {target}.")
    return {
        "amount": round(a.amount * rate, 2),
        "currency": target,
        "rate": rate,
        "rate_date": data["date"],
        "source": "European Central Bank via Frankfurter",
    }


FEEDS = {
    "top": "https://feeds.bbci.co.uk/news/rss.xml",
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "india": "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "health": "https://feeds.bbci.co.uk/news/health/rss.xml",
}


class News(Args):
    topic: Literal["top", "world", "india", "business", "technology", "science", "health"] = "top"


@tool("get_news", "Get current headlines from BBC News.", News, lambda a: f"News: {a.topic}")
def get_news(ctx: Context, a: News):
    try:
        response = httpx.get(FEEDS[a.topic], timeout=15, follow_redirects=True)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
    except (httpx.HTTPError, ElementTree.ParseError):
        raise ToolError("The news service could not be reached.") from None
    out = []
    for item in root.iter("item"):
        published = item.findtext("pubDate")
        try:
            published = parsedate_to_datetime(published).astimezone(UTC).isoformat()
        except (TypeError, ValueError):
            pass
        out.append(
            {
                "headline": item.findtext("title"),
                "link": item.findtext("link"),
                "published": published,
            }
        )
    return {"source": "BBC News", "stories": out[:10]}


class Search(Args):
    query: str = Field(min_length=1, max_length=300)


@tool(
    "search_web",
    "Search the web for current information. Cite the links you use.",
    Search,
    lambda a: f"Search the web: {a.query}",
    available=lambda ctx: bool(get_settings().tavily_api_key),
)
def search_web(ctx: Context, a: Search):
    try:
        response = httpx.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {get_settings().tavily_api_key}"},
            json={"query": a.query, "max_results": 6},
            timeout=20,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
    except (httpx.HTTPError, ValueError):
        raise ToolError("Web search is unavailable right now.") from None
    return [{"title": r["title"], "url": r["url"], "text": r["content"][:900]} for r in results]


@tool(
    "search_wikipedia",
    "Look up a subject on Wikipedia.",
    Search,
    lambda a: f"Search Wikipedia: {a.query}",
)
def search_wikipedia(ctx: Context, a: Search):
    data = _get_json(
        "https://en.wikipedia.org/w/api.php",
        action="query",
        format="json",
        generator="search",
        gsrsearch=a.query,
        gsrlimit=3,
        prop="extracts|info",
        exintro=1,
        explaintext=1,
        exlimit=3,
        inprop="url",
    )
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p["index"])
    if not pages:
        raise ToolError("Wikipedia has no matching article.")
    return [
        {"title": p["title"], "url": p["fullurl"], "text": p.get("extract", "")[:2500]}
        for p in pages
    ]


class ReadPage(Args):
    url: str = Field(max_length=2000)


@tool(
    "read_webpage",
    "Read a public web page the user gave or a search found.",
    ReadPage,
    lambda a: f"Read {re.sub(r'^https?://', '', a.url)[:80]}",
)
def read_webpage(ctx: Context, a: ReadPage):
    try:
        return readable(a.url)
    except FetchError as exc:
        raise ToolError(str(exc)) from None


# --- Documents -----------------------------------------------------------------------------------


def _has_documents(ctx: Context) -> bool:
    # Photos have no text to search. They are shown to the model directly.
    return ctx.db.query(DocumentChunk.id).filter_by(user_id=ctx.user.id).first() is not None


@tool(
    "list_documents", "List the user's uploaded documents with their ids.", available=_has_documents
)
def list_documents(ctx: Context, a: NoArgs):
    rows = (
        ctx.db.query(Document)
        .filter(Document.user_id == ctx.user.id, Document.content_type != "image/jpeg")
        .order_by(Document.created_at.desc())
    )
    return [
        {"id": d.id, "filename": d.filename, "pages": d.pages, "uploaded": ctx.show(d.created_at)}
        for d in rows.limit(100)
    ]


class SearchDocuments(Args):
    query: str = Field(min_length=2, max_length=300, description="Key words likely to appear in it")
    document_id: str = Field(default="", description="One document, or empty for all of them")


@tool(
    "search_documents",
    "Find passages in the user's uploaded documents. Cite the filename and page.",
    SearchDocuments,
    lambda a: f"Search documents: {a.query}",
    available=_has_documents,
)
def search_documents(ctx: Context, a: SearchDocuments):
    if a.document_id:
        _own(ctx, Document, a.document_id)
    hits = documents.search(ctx.db, ctx.user.id, a.query, a.document_id or None)
    if not hits:
        return "No matching passages. Try other words."
    return [{"file": name, "page": c.page, "text": c.content} for c, name in hits]


class ReadDocument(Args):
    document_id: str
    part: int = Field(default=1, ge=1, description="Long documents are read in numbered parts")


@tool(
    "read_document",
    "Read a whole document in order, part by part, for example to summarise it.",
    ReadDocument,
    lambda a: "Read document",
    available=_has_documents,
)
def read_document(ctx: Context, a: ReadDocument):
    doc = _own(ctx, Document, a.document_id)
    size = 5
    chunks = ctx.db.query(DocumentChunk).filter_by(document_id=doc.id, user_id=ctx.user.id)
    parts = max(1, -(-chunks.count() // size))
    if a.part > parts:
        raise ToolError(f"This document has only {parts} parts.")
    rows = chunks.order_by(DocumentChunk.position).offset((a.part - 1) * size).limit(size)
    if tables.is_table(doc.filename):
        raise ToolError("Use analyse_table for this file. Its overview is in the conversation.")
    text = "\n".join(f"[page {c.page}] {c.content}" for c in rows)
    return {"file": doc.filename, "part": a.part, "parts": parts, "text": text}


def _has_tables(ctx: Context) -> bool:
    names = ctx.db.query(Document.filename).filter_by(user_id=ctx.user.id)
    return any(tables.is_table(name) for (name,) in names)


class AnalyseTable(Args):
    document_id: str
    operation: Literal["sum", "average", "min", "max", "count"]
    column: str = Field(default="", description="Column to calculate with. Not needed for count")
    group_by: str = Field(default="", description="Column to split the result by, or empty")
    where_column: str = Field(default="", description="Only rows where this column...")
    where_value: str = Field(default="", description="...equals this value")


@tool(
    "analyse_table",
    "Calculate exact figures from all rows of an uploaded CSV or Excel file. Always use this "
    "for totals, averages, rankings and counts. Never add up rows yourself.",
    AnalyseTable,
    lambda a: (
        f"Calculate {a.operation}{' of ' + a.column if a.column else ''}"
        + (f" by {a.group_by}" if a.group_by else "")
    ),
    available=_has_tables,
)
def analyse_table(ctx: Context, a: AnalyseTable):
    doc = _own(ctx, Document, a.document_id)
    if not tables.is_table(doc.filename):
        raise ToolError("This works only with CSV and Excel files.")
    try:
        return tables.analyse(
            doc.filename, doc.data, a.operation, a.column, a.group_by, a.where_column, a.where_value
        )
    except tables.TableError as exc:
        raise ToolError(str(exc)) from None


# --- Gmail and Calendar --------------------------------------------------------------------------


def _connected(service: str):
    def check(ctx: Context) -> bool:
        q = ctx.db.query(Integration.id).filter_by(user_id=ctx.user.id, service=service)
        return get_settings().google_enabled and q.first() is not None

    return check


def _google(fn, *args):
    try:
        return fn(*args)
    except google.GoogleError as exc:
        raise ToolError(str(exc)) from None


class SearchEmail(Args):
    query: str = Field(
        default="in:inbox newer_than:3d", max_length=300, description="Gmail search syntax"
    )
    limit: int = Field(default=8, ge=1, le=15)


@tool(
    "search_email",
    "Search the user's Gmail. Returns sender, subject, date and a snippet.",
    SearchEmail,
    lambda a: f"Search Gmail: {a.query}",
    available=_connected("gmail"),
)
def search_email(ctx: Context, a: SearchEmail):
    return _google(google.search_mail, ctx.db, ctx.user.id, a.query, a.limit)


class SendEmail(Args):
    to: EmailStr
    subject: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    body: str = Field(min_length=1, max_length=20000)


@tool(
    "send_email",
    "Send an email from the user's Gmail. The user is asked to confirm.",
    SendEmail,
    lambda a: f"Send email to {a.to}: {a.subject}",
    confirm=True,
    available=_connected("gmail"),
)
def send_email(ctx: Context, a: SendEmail):
    _google(google.send_mail, ctx.db, ctx.user.id, a.to, a.subject, a.body)
    return f"Sent to {a.to}."


class ListEvents(Args):
    start: str = Field(description="Local date and time")
    days: int = Field(default=1, ge=1, le=31)


@tool(
    "list_calendar_events",
    "List events in the user's Google Calendar.",
    ListEvents,
    lambda a: "Check calendar",
    available=_connected("google_calendar"),
)
def list_calendar_events(ctx: Context, a: ListEvents):
    start = ctx.when(a.start)
    end = start + timedelta(days=a.days)
    return _google(google.list_events, ctx.db, ctx.user.id, start.isoformat(), end.isoformat())


class CreateEvent(Args):
    title: str = Field(min_length=1, max_length=200)
    start: str = Field(description="Local date and time")
    minutes: int = Field(default=60, ge=5, le=1440)
    location: str = Field(default="", max_length=200)


@tool(
    "create_calendar_event",
    "Add an event to Google Calendar. The user is asked to confirm.",
    CreateEvent,
    lambda a: f"Add to calendar: {a.title}, {a.start.replace('T', ' ')}",
    confirm=True,
    available=_connected("google_calendar"),
)
def create_calendar_event(ctx: Context, a: CreateEvent):
    start = ctx.when(a.start)
    link = _google(
        google.create_event,
        ctx.db,
        ctx.user.id,
        a.title,
        start.isoformat(),
        (start + timedelta(minutes=a.minutes)).isoformat(),
        ctx.user.profile.timezone,
        a.location,
    )
    return {"created": a.title, "start": ctx.show(start), "link": link}


# --- Windows desktop -----------------------------------------------------------------------------
# The server only forwards these. The desktop app checks its own permissions, asks its user where
# needed, performs the action and reports the result.


class OpenApp(Args):
    name: str = Field(
        max_length=80, description="A name from the user's configured application list"
    )


class OpenUrl(Args):
    url: str = Field(max_length=2000, pattern=r"^https?://")


class DesktopPath(Args):
    path: str = Field(max_length=500, description="Full path inside a folder the user permitted")


class FindFiles(Args):
    name: str = Field(min_length=2, max_length=100, description="Part of the file name")


class ClipboardText(Args):
    text: str = Field(max_length=20000)


for _name, _description, _args, _label in [
    ("desktop_open_app", "Open an application the user configured on this computer.", OpenApp,
     lambda a: f"Open {a.name}"),
    ("desktop_open_url", "Open a website in the user's browser on this computer.", OpenUrl,
     lambda a: f"Open {a.url[:80]}"),
    ("desktop_open_path", "Open a file or folder on this computer.", DesktopPath,
     lambda a: f"Open {a.path[-80:]}"),
    ("desktop_find_files", "Search file names in the folders the user permitted.", FindFiles,
     lambda a: f"Find files named {a.name}"),
    ("desktop_system_info", "Get this computer's system, memory, disk and battery details.", NoArgs,
     lambda a: "Check this computer"),
    ("desktop_read_clipboard", "Read the text on this computer's clipboard.", NoArgs,
     lambda a: "Read clipboard"),
    ("desktop_write_clipboard", "Put text on this computer's clipboard.", ClipboardText,
     lambda a: "Copy to clipboard"),
]:  # fmt: skip
    REGISTRY[_name] = Tool(_name, _description, _args, None, _label)
