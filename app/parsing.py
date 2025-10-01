from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, time, timezone
import re
from typing import Optional

from zoneinfo import ZoneInfo

from .utils.timezone import combine_local_datetime, to_utc

MAX_NOTE_LENGTH = 5000

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EU_DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
QUICK_INPUT_RE = re.compile(
    r"""
    ^\s*
    (?:(?P<date_iso>\d{4}-\d{2}-\d{2})|(?P<date_eu>\d{2}\.\d{2}\.\d{4}))?
    (?:\s+)?
    (?P<time>\d{1,2}:\d{2})?
    (?:\s*(?:\||;|—|–| - )\s*)?
    (?P<text>.+)?
    $
    """,
    re.VERBOSE,
)
DATE_KEYWORDS = {
    "today": 0,
    "сьогодні": 0,
    "сегодня": 0,
    "tomorrow": 1,
    "завтра": 1,
}


class ParsingError(ValueError):
    """Raised when user input cannot be parsed."""


@dataclass(slots=True)
class ParsedQuickInput:
    text: str
    local_date: date
    local_time: Optional[time]
    dt_utc: Optional[datetime]
    needs_time: bool


def _parse_date_token(raw: str) -> date:
    value = raw.strip()
    if ISO_DATE_RE.match(value):
        return datetime.strptime(value, "%Y-%m-%d").date()
    if EU_DATE_RE.match(value):
        return datetime.strptime(value, "%d.%m.%Y").date()
    raise ParsingError(
        "Невірна дата. Використайте формат YYYY-MM-DD або DD.MM.YYYY."
    )


def _parse_time_token(raw: str) -> time:
    value = raw.strip()
    if not TIME_RE.match(value):
        raise ParsingError("Невірний час. Формат має бути HH:MM.")
    hour_str, minute_str = value.split(":", maxsplit=1)
    hour = int(hour_str)
    minute = int(minute_str)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ParsingError("Невірний час. Діапазон 00:00-23:59.")
    return time(hour=hour, minute=minute)


def parse_quick_note_input(message: str, tz: ZoneInfo) -> ParsedQuickInput:
    text = message.strip()
    if not text:
        raise ParsingError("Повідомлення порожнє. Додайте дату, час і текст.")

    match = QUICK_INPUT_RE.match(text)
    if not match:
        raise ParsingError(
            "Не вдалося розпізнати запис. Приклад: 2025-10-01 14:30 | Зустріч."
        )

    date_token = match.group("date_iso") or match.group("date_eu")
    time_token = match.group("time")
    text_part = (match.group("text") or "").strip()

    if not date_token and not time_token:
        raise ParsingError(
            "Додайте дату й час перед текстом. Наприклад: 01.10.2025 14:30 | Завдання."
        )

    if not text_part:
        raise ParsingError("Опишіть завдання після дати й часу.")

    if len(text_part) > MAX_NOTE_LENGTH:
        raise ParsingError("Текст занадто довгий (максимум 5000 символів).")

    now_local = datetime.now(timezone.utc).astimezone(tz)
    local_date = _parse_date_token(date_token) if date_token else now_local.date()

    if time_token:
        local_time = _parse_time_token(time_token)
        dt_local = combine_local_datetime(local_date, local_time, tz)
        dt_utc = to_utc(dt_local)
        return ParsedQuickInput(
            text=text_part,
            local_date=local_date,
            local_time=local_time,
            dt_utc=dt_utc,
            needs_time=False,
        )

    return ParsedQuickInput(
        text=text_part,
        local_date=local_date,
        local_time=None,
        dt_utc=None,
        needs_time=True,
    )


def parse_date_input(value: str, tz: ZoneInfo) -> date:
    cleaned = value.strip().lower()
    if cleaned in DATE_KEYWORDS:
        offset = DATE_KEYWORDS[cleaned]
        current = datetime.now(timezone.utc).astimezone(tz).date()
        return current + timedelta(days=offset)
    return _parse_date_token(value)


def parse_time_input(value: str) -> time:
    return _parse_time_token(value)


def parse_export_range(argument: str, tz: ZoneInfo) -> tuple[date, date]:
    parts = argument.split("..", maxsplit=1)
    if len(parts) != 2:
        raise ParsingError("Діапазон має бути у форматі YYYY-MM-DD..YYYY-MM-DD.")
    start = _parse_date_token(parts[0])
    end = _parse_date_token(parts[1])
    if start > end:
        raise ParsingError("Початок діапазону не може бути пізніше кінця.")
    return start, end
