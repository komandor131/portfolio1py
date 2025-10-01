from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from zoneinfo import ZoneInfo

from app.parsing import (
    MAX_NOTE_LENGTH,
    ParsingError,
    parse_date_input,
    parse_quick_note_input,
    parse_time_input,
)


def test_parse_quick_iso_format() -> None:
    tz = ZoneInfo("Europe/Kyiv")
    result = parse_quick_note_input("2025-10-01 09:00 | Дзвінок з командою", tz)
    assert result.needs_time is False
    assert result.local_date == date(2025, 10, 1)
    assert result.local_time is not None
    assert result.local_time.hour == 9
    assert result.text == "Дзвінок з командою"
    assert result.dt_utc is not None
    assert result.dt_utc.tzinfo is not None


def test_parse_quick_eu_format_with_separator() -> None:
    tz = ZoneInfo("Europe/Kyiv")
    result = parse_quick_note_input("01.10.2025 14:30; Фіналізувати звіт", tz)
    assert result.local_date == date(2025, 10, 1)
    assert result.local_time is not None
    assert (result.local_time.hour, result.local_time.minute) == (14, 30)
    assert result.text == "Фіналізувати звіт"


def test_parse_quick_missing_time_requests_follow_up() -> None:
    tz = ZoneInfo("Europe/Kyiv")
    result = parse_quick_note_input("16:45 | Поїхати на зустріч", tz)
    assert result.needs_time is True
    assert result.local_time is None
    assert result.text == "Поїхати на зустріч"


def test_parse_quick_invalid_input() -> None:
    tz = ZoneInfo("Europe/Kyiv")
    with pytest.raises(ParsingError):
        parse_quick_note_input("Просто текст без даних", tz)


def test_parse_date_keywords() -> None:
    tz = ZoneInfo("Europe/Kyiv")
    today = datetime.now(timezone.utc).astimezone(tz).date()
    assert parse_date_input("сьогодні", tz) == today


def test_parse_time_validation() -> None:
    parse_time_input("00:01")
    with pytest.raises(ParsingError):
        parse_time_input("24:00")
