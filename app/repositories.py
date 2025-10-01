from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Note, UserSettings
from .utils.timezone import now_utc


@dataclass(slots=True)
class NoteCreate:
    user_id: int
    chat_id: int
    dt_utc: datetime
    text: str


@dataclass(slots=True)
class NoteUpdate:
    dt_utc: Optional[datetime] = None
    text: Optional[str] = None


class NotesRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, data: NoteCreate) -> Note:
        note = Note(
            user_id=data.user_id,
            chat_id=data.chat_id,
            dt_utc=data.dt_utc,
            text=data.text,
            created_at_utc=now_utc(),
        )
        self._session.add(note)
        await self._session.flush()
        await self._session.refresh(note)
        return note

    async def list_in_range(
        self, *, user_id: int, start: datetime, end: datetime
    ) -> Sequence[Note]:
        stmt = (
            select(Note)
            .where(
                Note.user_id == user_id,
                Note.dt_utc >= start,
                Note.dt_utc <= end,
            )
            .order_by(Note.dt_utc)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, *, note_id: int, user_id: int) -> Optional[Note]:
        stmt = select(Note).where(Note.id == note_id, Note.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def update(
        self, *, note_id: int, user_id: int, payload: NoteUpdate
    ) -> Optional[Note]:
        note = await self.get_by_id(note_id=note_id, user_id=user_id)
        if note is None:
            return None
        if payload.dt_utc is not None:
            note.dt_utc = payload.dt_utc
        if payload.text is not None:
            note.text = payload.text
        await self._session.flush()
        await self._session.refresh(note)
        return note

    async def delete(self, *, note_id: int, user_id: int) -> bool:
        note = await self.get_by_id(note_id=note_id, user_id=user_id)
        if note is None:
            return False
        await self._session.delete(note)
        return True


class UserSettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: int) -> Optional[UserSettings]:
        stmt = select(UserSettings).where(UserSettings.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(self, *, user_id: int, timezone: str) -> UserSettings:
        record = await self.get(user_id)
        if record is None:
            record = UserSettings(user_id=user_id, timezone=timezone)
            self._session.add(record)
        else:
            record.timezone = timezone
        await self._session.flush()
        await self._session.refresh(record)
        return record
