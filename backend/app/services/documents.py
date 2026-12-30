"""Text extraction, chunking and passage retrieval for uploaded documents."""

import io
import math
import re
from collections import Counter

from pypdf import PdfReader
from sqlalchemy.orm import Session

from ..models import Document, DocumentChunk

CHUNK_CHARS = 1100
OVERLAP_CHARS = 150
MAX_PAGES = 500
MAX_TEXT_CHARS = 2_000_000
WORD = re.compile(r"\w+", re.UNICODE)
STOP = set(
    "a an and are as at be by do does for from has have how i in is it of on or that the this to "
    "was were what when where which who why will with you your about can could my me".split()
)


class UnreadableDocument(ValueError):
    pass


def extract(filename: str, data: bytes) -> tuple[str, list[str]]:
    """Return (content type, text per page). The file's own bytes decide, not its label."""
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if data[:1024].lstrip().startswith(b"%PDF-"):
        if suffix != "pdf":
            raise UnreadableDocument("This is a PDF, but its name does not end in .pdf.")
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise UnreadableDocument("This PDF is password protected.")
            if len(reader.pages) > MAX_PAGES:
                raise UnreadableDocument(f"PDFs are limited to {MAX_PAGES} pages.")
            pages, total = [], 0
            for page in reader.pages:
                text = (page.extract_text() or "").replace("\x00", "")
                total += len(text)
                if total > MAX_TEXT_CHARS:
                    raise UnreadableDocument("This PDF contains too much text.")
                pages.append(text)
        except UnreadableDocument:
            raise
        except Exception as exc:
            raise UnreadableDocument("This PDF is damaged and could not be read.") from exc
        if not "".join(pages).strip():
            raise UnreadableDocument(
                "No text was found, so this looks like a scan. Add a photo of the page instead."
            )
        return "application/pdf", pages
    if suffix not in ("txt", "md", "csv"):
        raise UnreadableDocument("Use a photo, PDF, Word, Excel, PowerPoint, TXT, MD or CSV file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UnreadableDocument("This text file is not saved as UTF-8.") from None
    if "\x00" in text:
        raise UnreadableDocument("This does not look like a text file.")
    if not text.strip():
        raise UnreadableDocument("This file is empty.")
    if len(text) > MAX_TEXT_CHARS:
        raise UnreadableDocument("This file contains too much text.")
    return "text/plain", [text]


def chunk(pages: list[str]) -> list[tuple[int, str]]:
    out = []
    for number, text in enumerate(pages, 1):
        text = re.sub(r"[ \t]+", " ", text).strip()
        start = 0
        while start < len(text):
            end = min(start + CHUNK_CHARS, len(text))
            if end < len(text):
                # Prefer to stop at a paragraph, then a sentence, then a word.
                for mark in ("\n\n", ". ", "\n", " "):
                    cut = text.rfind(mark, start + CHUNK_CHARS // 2, end)
                    if cut > 0:
                        end = cut + len(mark)
                        break
            piece = text[start:end].strip()
            if piece:
                out.append((number, piece))
            if end >= len(text):
                break
            start = max(end - OVERLAP_CHARS, start + 1)
    return out


def terms(text: str) -> list[str]:
    words = (w.lower() for w in WORD.findall(text))
    # A light plural strip lets "invoices" match "invoice".
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in words
        if w not in STOP
    ]


def search(db: Session, user_id: str, query: str, document_id: str | None = None, limit: int = 6):
    """BM25 ranking over the user's own passages. Runs on a small CPU and needs no model."""
    rows = (
        db.query(DocumentChunk, Document.filename)
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(DocumentChunk.user_id == user_id, Document.user_id == user_id)
    )
    if document_id:
        rows = rows.filter(DocumentChunk.document_id == document_id)
    rows = rows.all()
    wanted = set(terms(query))
    if not rows or not wanted:
        return []
    counts = [Counter(terms(c.content)) for c, _ in rows]
    average = sum(sum(c.values()) for c in counts) / len(counts) or 1
    frequency = {t: sum(1 for c in counts if t in c) for t in wanted}
    scored = []
    for (row, filename), count in zip(rows, counts, strict=True):
        length = sum(count.values())
        score = sum(
            math.log(1 + (len(rows) - frequency[t] + 0.5) / (frequency[t] + 0.5))
            * count[t]
            * 2.5
            / (count[t] + 1.5 * (0.25 + 0.75 * length / average))
            for t in wanted
            if count[t]
        )
        if score > 0:
            scored.append((score, row, filename))
    scored.sort(key=lambda item: -item[0])
    return [(row, filename) for _, row, filename in scored[:limit]]
