from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db import create_engine, create_session_factory, init_db, session_scope
from app.repositories import NoteCreate, NoteUpdate, NotesRepository, UserSettingsRepository


@pytest.fixture
async def session_factory(tmp_path: Path):
    db_path = tmp_path / "test_timepad.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine)
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_notes_repository_crud(session_factory) -> None:
    dt_utc = datetime(2025, 10, 1, 12, 30, tzinfo=timezone.utc)
    async with session_scope(session_factory) as session:
        notes_repo = NotesRepository(session)
        note = await notes_repo.create(
            NoteCreate(user_id=1, chat_id=100, dt_utc=dt_utc, text="Перша нотатка")
        )
        note_id = note.id

    async with session_scope(session_factory) as session:
        notes_repo = NotesRepository(session)
        start = dt_utc - timedelta(hours=1)
        end = dt_utc + timedelta(hours=1)
        notes = await notes_repo.list_in_range(user_id=1, start=start, end=end)
        assert len(notes) == 1
        assert notes[0].id == note_id

    async with session_scope(session_factory) as session:
        notes_repo = NotesRepository(session)
        updated = await notes_repo.update(
            note_id=note_id,
            user_id=1,
            payload=NoteUpdate(text="Оновлена нотатка"),
        )
        assert updated is not None
        assert updated.text == "Оновлена нотатка"

    async with session_scope(session_factory) as session:
        notes_repo = NotesRepository(session)
        deleted = await notes_repo.delete(note_id=note_id, user_id=1)
        assert deleted is True


@pytest.mark.asyncio
async def test_user_settings_repository(session_factory) -> None:
    async with session_scope(session_factory) as session:
        repo = UserSettingsRepository(session)
        record = await repo.upsert(user_id=42, timezone="Europe/Kyiv")
        assert record.timezone == "Europe/Kyiv"

    async with session_scope(session_factory) as session:
        repo = UserSettingsRepository(session)
        record = await repo.get(42)
        assert record is not None
        assert record.timezone == "Europe/Kyiv"
