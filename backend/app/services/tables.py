"""Works out figures from CSV and Excel files, so that the model never has to add up rows itself."""

import csv
import io
import re
import statistics
import zipfile
from collections import defaultdict

from defusedxml import ElementTree

from .attachments import _local

MAX_ROWS = 200_000
MAX_COLUMNS = 60
TABLES = ("csv", "xlsx")


class TableError(ValueError):
    pass


def is_table(filename: str) -> bool:
    return filename.rsplit(".", 1)[-1].lower() in TABLES


def _column(reference: str) -> int:
    index = 0
    for letter in re.match(r"[A-Z]*", reference)[0]:
        index = index * 26 + ord(letter) - 64
    return index - 1


def _xlsx(data: bytes) -> list[list[str]]:
    """Rows of the first sheet that has any. Empty cells are kept, so columns stay aligned."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for item in ElementTree.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join(n.text or "" for n in item.iter() if _local(n.tag) == "t"))
        sheets = [n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
        for name in sorted(sheets, key=lambda n: int(re.search(r"(\d+)\.xml", n)[1])):
            rows = []
            for row in ElementTree.fromstring(z.read(name)).iter():
                if _local(row.tag) != "row":
                    continue
                cells: list[str] = []
                for cell in row:
                    parts = {_local(n.tag): n.text or "" for n in cell.iter()}
                    value = parts.get("v", parts.get("t", ""))
                    if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                    at = _column(cell.get("r", ""))
                    at = len(cells) if at < 0 else at
                    if at < MAX_COLUMNS:
                        cells += [""] * (at + 1 - len(cells))
                        cells[at] = value
                if any(cells):
                    rows.append(cells)
            if rows:
                return rows
    return []


def _csv(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8-sig", "replace")
    try:
        dialect = csv.Sniffer().sniff(text[:8000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        return [row[:MAX_COLUMNS] for row in csv.reader(io.StringIO(text), dialect) if any(row)]
    except csv.Error as exc:
        raise TableError("This table could not be read.") from exc


def load(filename: str, data: bytes) -> tuple[list[str], list[list[str]]]:
    """Return (column names, rows). The first row is taken as the names."""
    rows = _xlsx(data) if filename.lower().endswith(".xlsx") else _csv(data)
    if len(rows) < 2:
        raise TableError("This table has no data rows.")
    width = min(MAX_COLUMNS, max(len(r) for r in rows[:1000]))
    header = [h.strip() or f"Column {i + 1}" for i, h in enumerate(rows[0][:width])]
    header += [f"Column {i + 1}" for i in range(len(header), width)]
    body = [(r + [""] * (width - len(r)))[:width] for r in rows[1 : MAX_ROWS + 1]]
    return header, body


def number(value: str) -> float | None:
    """Read 1,234.50, ₹1,23,456, (200) or 15%. Anything else is not a number."""
    text = value.strip().strip("₹$€£ ")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").rstrip("%").replace(",", "").strip()
    if not re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d{1,3})?", text):
        return None
    return -float(text) if negative else float(text)


def _numbers(rows, at) -> tuple[list[float], int]:
    """Numbers in a column, and how many filled cells are not numbers."""
    filled = [r[at] for r in rows if r[at].strip()]
    found = [n for n in map(number, filled) if n is not None]
    return found, len(filled) - len(found)


def _round(value: float) -> float | int:
    return int(value) if value == int(value) else round(value, 2)


SMALL = 4500  # characters


def overview(filename: str, data: bytes) -> str:
    """Every column described in a line, with figures calculated from all rows. Small tables are
    followed by all of their rows, so that questions about their content can be answered too."""
    header, rows = load(filename, data)
    lines = [f"{len(rows)} data rows, {len(header)} columns. Figures are calculated from all rows."]
    for at, name in enumerate(header[:30]):
        values = [r[at].strip() for r in rows if r[at].strip()]
        empty = len(rows) - len(values)
        note = f", {empty} empty" if empty else ""
        numbers, other = _numbers(rows, at)
        identifier = re.search(r"(^|[\s_])(id|code|no|zip|pin|phone|year)$", name, re.I)
        if numbers and other <= len(values) * 0.05 and not identifier:
            lines.append(
                f"- {name}: numbers{note}; total {_round(sum(numbers))}, average "
                f"{_round(statistics.fmean(numbers))}, lowest {_round(min(numbers))}, highest "
                f"{_round(max(numbers))}"
            )
            continue
        counts: dict[str, int] = defaultdict(int)
        for v in values:
            counts[v] += 1
        if len(counts) <= max(20, len(values) // 20):
            top = sorted(counts.items(), key=lambda c: -c[1])[:6]
            shown = ", ".join(f"{v[:40]} ({n})" for v, n in top)
            lines.append(f"- {name}: {len(counts)} different values{note}; most common {shown}")
        elif values:
            low, high = min(values)[:40], max(values)[:40]
            lines.append(f"- {name}: {len(counts)} different values{note}, from {low} to {high}")
        else:
            lines.append(f"- {name}: empty")
    whole = "\n".join(" | ".join(r) for r in [header, *rows])
    if len(whole) <= SMALL:
        return "\n".join([*lines, "All rows:", whole])
    lines.append("First rows (read_document shows more):")
    lines += [" | ".join([*header][:30])] + [" | ".join(c[:40] for c in r[:30]) for r in rows[:4]]
    return "\n".join(lines)


def _find(header: list[str], name: str) -> int:
    wanted = name.strip().casefold()
    for at, known in enumerate(header):
        if known.casefold() == wanted:
            return at
    raise TableError(f"There is no column “{name}”. Columns: {', '.join(header)}.")


def analyse(
    filename: str,
    data: bytes,
    operation: str,
    column: str = "",
    group_by: str = "",
    where_column: str = "",
    where_value: str = "",
    limit: int = 20,
) -> dict:
    header, rows = load(filename, data)
    if where_column:
        at = _find(header, where_column)
        wanted = where_value.strip().casefold()
        rows = [r for r in rows if r[at].strip().casefold() == wanted]
        if not rows:
            raise TableError(f"No row has {where_column} equal to “{where_value}”.")
    value_at = None
    if operation != "count":
        if not column:
            raise TableError("Name the column to calculate with.")
        value_at = _find(header, column)
    group_at = _find(header, group_by) if group_by else None
    groups: dict[str, list] = defaultdict(list)
    ignored = 0
    for r in rows:
        key = (r[group_at].strip() or "(empty)") if group_at is not None else "all rows"
        if value_at is None:
            groups[key].append(1)
        elif (n := number(r[value_at])) is not None:
            groups[key].append(n)
        elif r[value_at].strip():
            ignored += 1
    if not groups:
        raise TableError(f"“{column}” has no numbers.")
    work = {"sum": sum, "average": statistics.fmean, "min": min, "max": max, "count": len}
    results = {k: _round(work[operation](v)) for k, v in groups.items()}
    ordered = sorted(results.items(), key=lambda kv: -kv[1])
    label = header[group_at] if group_at is not None else "scope"
    out = {
        "operation": operation,
        "column": column or "rows",
        "rows_used": sum(map(len, groups.values())),
        "results": [{label: k, "value": v} for k, v in ordered[:limit]],
    }
    if len(ordered) > limit:
        out["note"] = f"Showing the {limit} largest of {len(ordered)} groups."
    if ignored:
        out["ignored_cells_that_are_not_numbers"] = ignored
    return out
