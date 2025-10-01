from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Iterable, List, Optional, Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from zoneinfo import ZoneInfo

from .db import session_scope
from .models import Note
from .parsing import MAX_NOTE_LENGTH
from .repositories import NoteCreate, NoteUpdate, NotesRepository, UserSettingsRepository
from .utils.timezone import DEFAULT_TIMEZONE, ensure_timezone, from_utc, to_utc

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class NoteView:
    id: int
    local_dt: datetime
    text: str


class BotMessages:
    @staticmethod
    def start(user_name: Optional[str]) -> str:
        who = user_name or "друже"
        return (
            f"Привіт, {who}! 👋 Я TimePad — твій помічник планування.\n"
            "Спробуй швидке додавання: 2025-10-01 14:30 | Дзвінок з командою.\n"
            "Команди: /add, /list, /export, /timezone, /help."
        )

    @staticmethod
    def help_text() -> str:
        return (
            "ℹ️ Мої можливості:\n"
            "• /add — покрокове додавання нотатки.\n"
            "• Швидко: 01.10.2025 14:30 | Фіналізувати звіт.\n"
            "• /list [today|week|дата] — показати записи.\n"
            "• /delete <id> — видалити нотатку.\n"
            "• /edit <id> — змінити дату, час або текст.\n"
            "• /export [today|week|дата..дата] — отримати CSV.\n"
            "• /timezone — встановити часовий пояс (Europe/Kyiv)."
        )

    @staticmethod
    def add_date_prompt() -> str:
        return (
            "📅 Вкажіть дату (YYYY-MM-DD або DD.MM.YYYY).\n"
            "Можна написати «сьогодні» або «завтра». /cancel — скасувати."
        )

    @staticmethod
    def add_time_prompt(local_date: date) -> str:
        formatted = local_date.strftime("%Y-%m-%d")
        return (
            f"⏰ Тепер час для {formatted}.\n"
            "Приклад: 14:30. /cancel — скасувати."
        )

    @staticmethod
    def add_text_prompt(local_date: date, local_time: time) -> str:
        time_str = local_time.strftime("%H:%M")
        return (
            f"✍️ Опишіть завдання для {local_date.strftime('%Y-%m-%d')} о {time_str}.\n"
            "До 5000 символів. /cancel — скасувати."
        )

    @staticmethod
    def add_confirm_prompt(view: NoteView) -> str:
        local_str = view.local_dt.strftime("%Y-%m-%d %H:%M")
        return (
            f"✅ Перевірте запис: [{local_str}] {view.text}\n"
            "Натисніть «Зберегти» або «Скасувати»."
        )

    @staticmethod
    def add_cancelled() -> str:
        return "Скасовано. Нотатку не збережено."

    @staticmethod
    def note_saved(view: NoteView) -> str:
        local_str = view.local_dt.strftime("%Y-%m-%d %H:%M")
        return f"✅ Нотатку збережено: [{local_str}] {view.text}"

    @staticmethod
    def quick_time_request(text: str, local_date: date) -> str:
        date_str = local_date.strftime("%Y-%m-%d")
        return (
            f"⏰ Вкажіть час для {date_str}.\n"
            f"Приклад: 16:45. Завдання: {text}"
        )

    @staticmethod
    def quick_time_saved(view: NoteView) -> str:
        return BotMessages.note_saved(view)

    @staticmethod
    def list_header(label: str) -> str:
        return f"📘 Записи за {label}:"

    @staticmethod
    def list_item(view: NoteView) -> str:
        local_str = view.local_dt.strftime("%d.%m.%Y %H:%M")
        return f"{view.id}. [{local_str}] {view.text}"

    @staticmethod
    def list_empty(label: str) -> str:
        return f"Нотаток за {label} не знайдено."

    @staticmethod
    def note_deleted(note_id: int) -> str:
        return f"🗑️ Нотатку #{note_id} видалено."

    @staticmethod
    def note_not_found(note_id: int) -> str:
        return f"Не знайшов нотатку #{note_id}. Перевірте ID."

    @staticmethod
    def timezone_prompt() -> str:
        return (
            "🌍 Вкажіть свій часовий пояс (IANA).\n"
            "Наприклад: Europe/Kyiv, Europe/Warsaw."
        )

    @staticmethod
    def timezone_saved(tz_name: str) -> str:
        return f"Часовий пояс встановлено: {tz_name}."

    @staticmethod
    def timezone_invalid() -> str:
        return "Не вдалося розпізнати часовий пояс. Спробуйте ще раз."

    @staticmethod
    def export_ready(label: str) -> str:
        return f"📄 Формую CSV за {label}..."

    @staticmethod
    def export_empty(label: str) -> str:
        return f"За {label} немає записів для експорту."

    @staticmethod
    def export_done(label: str) -> str:
        return f"✅ Готово! Надсилаю CSV за {label}."

    @staticmethod
    def edit_intro(view: NoteView) -> str:
        return (
            "✏️ Редагування нотатки:\n"
            f"Поточний запис: [{view.local_dt.strftime('%Y-%m-%d %H:%M')}] {view.text}"
        )

    @staticmethod
    def edit_date_prompt() -> str:
        return "📅 Нова дата (або «залишити», щоб не змінювати)."

    @staticmethod
    def edit_time_prompt() -> str:
        return "⏰ Новий час (HH:MM) або «залишити»."

    @staticmethod
    def edit_text_prompt() -> str:
        return "✍️ Новий текст або «залишити»."

    @staticmethod
    def edit_saved(view: NoteView) -> str:
        return BotMessages.note_saved(view)

    @staticmethod
    def edit_cancelled() -> str:
        return "Редагування скасовано."

    @staticmethod
    def text_too_long() -> str:
        return "Текст перевищує 5000 символів. Скоротіть його."

    @staticmethod
    def text_required() -> str:
        return "Опис завдання не може бути порожнім."

    @staticmethod
    def forward_summary(view: NoteView, username: Optional[str]) -> str:
        name = f"@{username}" if username else "користувача"
        local_str = view.local_dt.strftime("%Y-%m-%d %H:%M")
        return f"✅ [{local_str}] {view.text} (від {name})"


def _chunk_notes(items: Sequence[NoteView], size: int = 50) -> Iterable[Sequence[NoteView]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


def _format_label(start: datetime, end: datetime) -> str:
    start_str = start.strftime("%Y-%m-%d")
    end_str = end.strftime("%Y-%m-%d")
    if start_str == end_str:
        return start_str
    return f"{start_str} — {end_str}"


class TimePadService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        forward_chat_id: Optional[int] = None,
    ) -> None:
        self._session_factory = session_factory
        self._forward_chat_id = forward_chat_id
        self.messages = BotMessages()

    @property
    def forward_chat_id(self) -> Optional[int]:
        return self._forward_chat_id

    async def get_user_timezone(self, user_id: int) -> str:
        async with session_scope(self._session_factory) as session:
            repo = UserSettingsRepository(session)
            record = await repo.get(user_id)
            return record.timezone if record else DEFAULT_TIMEZONE

    async def set_user_timezone(self, user_id: int, tz_name: str) -> str:
        tz = ensure_timezone(tz_name)
        async with session_scope(self._session_factory) as session:
            repo = UserSettingsRepository(session)
            await repo.upsert(user_id=user_id, timezone=tz.key)
        logger.info("Set timezone for user=%s tz=%s", user_id, tz.key)
        return self.messages.timezone_saved(tz.key)

    def compose_local_datetime(self, *, tz_name: str, day: date, clock: time) -> datetime:
        tz = ensure_timezone(tz_name)
        return datetime.combine(day, clock, tzinfo=tz)

    def _validate_text(self, text: str) -> str:
        stripped = text.strip()
        if not stripped:
            raise ValueError(self.messages.text_required())
        if len(stripped) > MAX_NOTE_LENGTH:
            raise ValueError(self.messages.text_too_long())
        return stripped

    async def create_note(
        self,
        *,
        user_id: int,
        chat_id: int,
        tz_name: str,
        local_dt: datetime,
        text: str,
    ) -> NoteView:
        tz = ensure_timezone(tz_name)
        validated_text = self._validate_text(text)
        dt_utc = to_utc(local_dt)
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            note = await repo.create(
                NoteCreate(
                    user_id=user_id,
                    chat_id=chat_id,
                    dt_utc=dt_utc,
                    text=validated_text,
                )
            )
        logger.info("Note created user=%s note_id=%s", user_id, note.id)
        return NoteView(id=note.id, local_dt=from_utc(note.dt_utc, tz), text=note.text)

    async def list_notes(
        self,
        *,
        user_id: int,
        tz_name: str,
        start_local: datetime,
        end_local: datetime,
    ) -> List[str]:
        tz = ensure_timezone(tz_name)
        start_utc = to_utc(start_local)
        end_utc = to_utc(end_local)
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            notes = await repo.list_in_range(
                user_id=user_id,
                start=start_utc,
                end=end_utc,
            )
        views = [self._note_to_view(note, tz) for note in notes]
        label = _format_label(start_local, end_local)
        if not views:
            return [self.messages.list_empty(label)]
        messages: List[str] = []
        for batch in _chunk_notes(views):
            lines = [self.messages.list_header(label)]
            lines.extend(self.messages.list_item(view) for view in batch)
            messages.append("\n".join(lines))
        return messages

    async def delete_note(self, *, user_id: int, note_id: int) -> str:
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            success = await repo.delete(note_id=note_id, user_id=user_id)
        if success:
            logger.info("Note deleted user=%s note_id=%s", user_id, note_id)
            return self.messages.note_deleted(note_id)
        return self.messages.note_not_found(note_id)

    async def get_note_view(self, *, user_id: int, note_id: int) -> Optional[NoteView]:
        tz_name = await self.get_user_timezone(user_id)
        tz = ensure_timezone(tz_name)
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            note = await repo.get_by_id(note_id=note_id, user_id=user_id)
        if note is None:
            return None
        return self._note_to_view(note, tz)

    async def update_note(
        self,
        *,
        user_id: int,
        note_id: int,
        tz_name: str,
        new_local_dt: Optional[datetime],
        new_text: Optional[str],
    ) -> Optional[NoteView]:
        tz = ensure_timezone(tz_name)
        payload = NoteUpdate()
        if new_text is not None:
            payload.text = self._validate_text(new_text)
        if new_local_dt is not None:
            payload.dt_utc = to_utc(new_local_dt)
        if payload.dt_utc is None and payload.text is None:
            return await self.get_note_view(user_id=user_id, note_id=note_id)
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            updated = await repo.update(
                note_id=note_id,
                user_id=user_id,
                payload=payload,
            )
        if updated is None:
            return None
        logger.info("Note updated user=%s note_id=%s", user_id, note_id)
        return self._note_to_view(updated, tz)

    async def export_notes(
        self,
        *,
        user_id: int,
        tz_name: str,
        start_local: datetime,
        end_local: datetime,
    ) -> Optional[tuple[str, bytes]]:
        tz = ensure_timezone(tz_name)
        start_utc = to_utc(start_local)
        end_utc = to_utc(end_local)
        async with session_scope(self._session_factory) as session:
            repo = NotesRepository(session)
            notes = await repo.list_in_range(
                user_id=user_id,
                start=start_utc,
                end=end_utc,
            )
        if not notes:
            return None
        output = io.StringIO()
        writer = csv.writer(output, delimiter=';')
        writer.writerow(["id", "local_datetime", "text", "created_at"])
        for note in notes:
            local_dt = from_utc(note.dt_utc, tz)
            created_local = from_utc(note.created_at_utc, tz)
            writer.writerow(
                [
                    note.id,
                    local_dt.strftime("%Y-%m-%d %H:%M"),
                    note.text,
                    created_local.strftime("%Y-%m-%d %H:%M"),
                ]
            )
        if start_local.date() == end_local.date():
            filename = f"notes_{start_local.strftime('%Y%m%d')}.csv"
        else:
            filename = (
                f"notes_{start_local.strftime('%Y%m%d')}_{end_local.strftime('%Y%m%d')}.csv"
            )
        return filename, output.getvalue().encode("utf-8")

    def _note_to_view(self, note: Note, tz: ZoneInfo) -> NoteView:
        return NoteView(id=note.id, local_dt=from_utc(note.dt_utc, tz), text=note.text)
