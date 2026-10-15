import csv
import io

from fastapi import HTTPException
from pydantic import ValidationError

from app.estimating.schemas import LibraryInput, RateInput

HEADERS = [
    "cost_code",
    "description",
    "category",
    "unit",
    "currency",
    "rate",
    "effective_date",
    "is_demo_data",
]
MAX_CSV_BYTES = 1024 * 1024
MAX_ROWS = 500


def parse_rates(
    raw: bytes, metadata: LibraryInput
) -> tuple[str, list[tuple[RateInput, dict, int]]]:
    if not raw:
        raise HTTPException(422, "Rate CSV must contain data")
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "Rate CSV must be at most 1 MiB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "Rate CSV must be UTF-8") from exc
    if any(ord(c) < 32 and c not in "\r\n" for c in text) or "\x7f" in text:
        raise HTTPException(422, "Rate CSV contains unsupported control characters")
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    items = []
    codes = set()
    try:
        if reader.fieldnames != HEADERS:
            raise HTTPException(422, "Use the exact rate CSV template columns and order")
        for row in reader:
            if len(items) >= MAX_ROWS:
                raise HTTPException(413, "At most 500 rates are supported per immutable library")
            row_number = reader.line_num
            if None in row or any(v is None for v in row.values()):
                raise HTTPException(422, f"CSV row {row_number}: wrong column count")
            if row["is_demo_data"] not in {"true", "false"}:
                raise HTTPException(
                    422, f"CSV row {row_number}: is_demo_data must be true or false"
                )
            try:
                item = RateInput.model_validate(row)
            except ValidationError as exc:
                fields = ", ".join(str(e["loc"][0]) for e in exc.errors())
                raise HTTPException(422, f"CSV row {row_number}: invalid {fields}") from exc
            if item.currency != metadata.currency or item.effective_date != metadata.effective_date:
                raise HTTPException(
                    422,
                    f"CSV row {row_number}: currency and effective date must match library metadata; no FX",
                )
            if item.cost_code.casefold() in codes:
                raise HTTPException(422, f"CSV row {row_number}: duplicate cost code")
            codes.add(item.cost_code.casefold())
            items.append((item, row, row_number))
    except csv.Error as exc:
        raise HTTPException(422, "Malformed rate CSV") from exc
    if not items:
        raise HTTPException(422, "Rate CSV needs at least one rate row")
    return text, items


def csv_text(rows: list[list]) -> str:
    """Neutralize spreadsheet formulas in user-controlled cells, including metadata."""
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    for row in rows:
        safe = []
        for value in row:
            cell = "" if value is None else str(value)
            if cell.lstrip().startswith(("=", "+", "-", "@")) or cell.startswith(
                ("\t", "\r", "\n")
            ):
                cell = "'" + cell
            safe.append(cell)
        writer.writerow(safe)
    return output.getvalue()
