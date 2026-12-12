import csv
from datetime import date, datetime

from app.config import timezone
from app.queries.catalog import CODES, ENUMS, LABELS


CODE_FIELDS = {"status", "action", "entity_type", *ENUMS}


def display(value, field=None):
    if value is None or value == "":
        return "—"
    if isinstance(value, str) and field:
        # Audit records store the old and new values as text.
        if field.endswith("_at"):
            value = datetime.fromisoformat(value)
        elif field.endswith("_date"):
            value = date.fromisoformat(value)
        elif field.startswith("is_") and value in ("true", "false"):
            value = value == "true"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, datetime):
        return value.astimezone(timezone()).strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if field in CODE_FIELDS:
        return CODES.get(str(value), str(value))
    return str(value)


def csv_cell(text):
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def write_csv(output, columns, records):
    writer = csv.writer(output, delimiter=";")
    writer.writerow([LABELS.get(column, column) for column in columns])
    for record in records:
        writer.writerow(csv_cell(display(record.get(column), column)) for column in columns)
