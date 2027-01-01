"""Photos and Office files: turns uploads into something a model can use."""

import io
import re
import zipfile

from defusedxml import ElementTree
from PIL import Image, ImageOps, UnidentifiedImageError

from .documents import MAX_TEXT_CHARS, UnreadableDocument

PHOTO_TYPES = {"jpg", "jpeg", "png", "webp", "gif"}
OFFICE_TYPES = {"docx", "pptx", "xlsx"}
MAX_SIDE = 1600
MAX_PIXELS = 60_000_000
MAX_UNPACKED = 60 * 1024 * 1024


def photo(data: bytes) -> bytes:
    """Decode and write a new JPEG. That limits the size, proves that the file is an image, and
    drops hidden data such as the place where the photo was taken."""
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "GIF"]) as image:
            if image.width * image.height > MAX_PIXELS:
                raise UnreadableDocument("This photo is too large. Try a smaller one.")
            image.draft("RGB", (MAX_SIDE * 2, MAX_SIDE * 2))
            image = ImageOps.exif_transpose(image)
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            image = image.convert("RGBA")
            # Vision models misread small text, so small screenshots are enlarged.
            factor = min(3, MAX_SIDE / max(image.size))
            if factor > 1.15:
                size = [round(side * factor) for side in image.size]
                image = image.resize(size, Image.Resampling.LANCZOS)
            flat = Image.new("RGB", image.size, "white")
            flat.paste(image, mask=image.getchannel("A"))
    except UnidentifiedImageError:
        raise UnreadableDocument("Use a JPG, PNG, WEBP or GIF photo.") from None
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise UnreadableDocument("This photo is damaged and could not be read.") from None
    out = io.BytesIO()
    # Full colour detail keeps small coloured text, as in screenshots, readable.
    flat.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _number(name: str) -> int:
    return int(re.search(r"(\d+)\.xml$", name)[1])


def _paragraphs(root) -> list[str]:
    out = []
    for p in root.iter():
        if _local(p.tag) == "p":
            text = "".join(
                "\t" if _local(n.tag) == "tab" else n.text or ""
                for n in p.iter()
                if _local(n.tag) in ("t", "tab")
            )
            if text.strip():
                out.append(text)
    return out


def _sheet(root, shared: list[str]) -> str:
    rows = []
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        cells = []
        for cell in row:
            parts = {_local(n.tag): n.text or "" for n in cell.iter()}
            value = parts.get("v", parts.get("t", ""))
            if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                value = shared[int(value)]
            cells.append(value)
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def office(suffix: str, data: bytes) -> list[str]:
    """Text of a Word, PowerPoint or Excel file. One entry per document, slide or sheet."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise UnreadableDocument("This file is too large once unpacked.")
            names = z.namelist()

            def parse(name):
                return ElementTree.fromstring(z.read(name))

            def numbered(pattern):
                return sorted((n for n in names if re.fullmatch(pattern, n)), key=_number)

            if suffix == "docx":
                pages = ["\n\n".join(_paragraphs(parse("word/document.xml")))]
            elif suffix == "pptx":
                slides = numbered(r"ppt/slides/slide\d+\.xml")
                pages = ["\n".join(_paragraphs(parse(n))) for n in slides]
            else:
                shared = []
                if "xl/sharedStrings.xml" in names:
                    for item in parse("xl/sharedStrings.xml"):
                        shared.append(
                            "".join(n.text or "" for n in item.iter() if _local(n.tag) == "t")
                        )
                sheets = numbered(r"xl/worksheets/sheet\d+\.xml")
                pages = [_sheet(parse(n), shared) for n in sheets]
    except UnreadableDocument:
        raise
    except Exception as exc:
        raise UnreadableDocument("This file is damaged or password protected.") from exc
    if not "".join(pages).strip():
        raise UnreadableDocument("No text was found in this file.")
    if sum(map(len, pages)) > MAX_TEXT_CHARS:
        raise UnreadableDocument("This file contains too much text.")
    return [p.replace("\x00", "") for p in pages]
