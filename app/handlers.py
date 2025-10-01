from __future__ import annotations

import io
import logging
from datetime import date, datetime, timedelta, time, timezone
from typing import Any, Dict, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from .parsing import (
    MAX_NOTE_LENGTH,
    ParsingError,
    parse_date_input,
    parse_export_range,
    parse_quick_note_input,
    parse_time_input,
)
from .services import NoteView, TimePadService
from .utils.timezone import ensure_timezone

logger = logging.getLogger(__name__)

ADD_DATE, ADD_TIME, ADD_TEXT, ADD_CONFIRM = range(4)
EDIT_DATE, EDIT_TIME, EDIT_TEXT = range(4, 7)
TIMEZONE_SET = 7

CALLBACK_ADD_CONFIRM = "add_confirm"
CALLBACK_ADD_CANCEL = "add_cancel"

USER_DATA_ADD = "add_note"
USER_DATA_EDIT = "edit_note"
USER_DATA_QUICK = "quick_pending"


def _service(context: ContextTypes.DEFAULT_TYPE) -> TimePadService:
    service = context.application.bot_data.get("service")
    if not isinstance(service, TimePadService):
        raise RuntimeError("Service is not configured")
    return service


def register_handlers(application: Application, service: TimePadService) -> None:
    application.bot_data["service"] = service

    add_conversation = ConversationHandler(
        entry_points=[CommandHandler("add", add_start)],
        states={
            ADD_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_receive_date)],
            ADD_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_receive_time)],
            ADD_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_receive_text)],
            ADD_CONFIRM: [CallbackQueryHandler(add_confirm_callback, pattern="^add_")],
        },
        fallbacks=[CommandHandler("cancel", cancel_command)],
        name="add_note",
        persistent=False,
    )

    edit_conversation = ConversationHandler(
        entry_points=[CommandHandler("edit", edit_start)],
        states={
            EDIT_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_receive_date)],
            EDIT_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_receive_time)],
            EDIT_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_receive_text)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command)],
        name="edit_note",
        persistent=False,
    )

    timezone_conversation = ConversationHandler(
        entry_points=[CommandHandler("timezone", timezone_start)],
        states={
            TIMEZONE_SET: [MessageHandler(filters.TEXT & ~filters.COMMAND, timezone_receive)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command)],
        name="timezone",
        persistent=False,
    )

    application.add_handler(add_conversation)
    application.add_handler(edit_conversation)
    application.add_handler(timezone_conversation)
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("list", list_command))
    application.add_handler(CommandHandler("delete", delete_command))
    application.add_handler(CommandHandler("export", export_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_plain_text))


def _now_in_tz(tz_name: str) -> datetime:
    tz = ensure_timezone(tz_name)
    return datetime.now(timezone.utc).astimezone(tz)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    await update.message.reply_text(service.messages.start(update.effective_user.first_name))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    await update.message.reply_text(service.messages.help_text())


async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    if update.message is None:
        return ConversationHandler.END
    context.user_data[USER_DATA_ADD] = {}
    await update.message.reply_text(service.messages.add_date_prompt())
    return ADD_DATE


async def add_receive_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    message = update.message
    if message is None:
        return ADD_DATE
    user_id = update.effective_user.id
    tz_name = await service.get_user_timezone(user_id)
    tz = ensure_timezone(tz_name)
    try:
        local_date = parse_date_input(message.text or "", tz)
    except ParsingError as exc:
        await message.reply_text(str(exc))
        return ADD_DATE
    context.user_data.setdefault(USER_DATA_ADD, {})["date"] = local_date
    await message.reply_text(service.messages.add_time_prompt(local_date))
    return ADD_TIME


async def add_receive_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    if message is None:
        return ADD_TIME
    try:
        local_time = parse_time_input(message.text or "")
    except ParsingError as exc:
        await message.reply_text(str(exc))
        return ADD_TIME
    add_data = context.user_data.setdefault(USER_DATA_ADD, {})
    add_data["time"] = local_time
    service = _service(context)
    await message.reply_text(service.messages.add_text_prompt(add_data["date"], local_time))
    return ADD_TEXT


async def add_receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    message = update.message
    if message is None:
        return ADD_TEXT
    add_data = context.user_data.get(USER_DATA_ADD, {})
    text = (message.text or "").strip()
    if not text:
        await message.reply_text(service.messages.text_required())
        return ADD_TEXT
    if len(text) > MAX_NOTE_LENGTH:
        await message.reply_text(service.messages.text_too_long())
        return ADD_TEXT
    user_id = update.effective_user.id
    tz_name = await service.get_user_timezone(user_id)
    local_date: date = add_data["date"]
    local_time: time = add_data["time"]
    local_dt = service.compose_local_datetime(tz_name=tz_name, day=local_date, clock=local_time)
    preview = NoteView(id=0, local_dt=local_dt, text=text)
    add_data.update(
        {
            "text": text,
            "local_dt": local_dt,
            "tz_name": tz_name,
            "chat_id": update.effective_chat.id,
        }
    )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("💾 Зберегти", callback_data=CALLBACK_ADD_CONFIRM),
                InlineKeyboardButton("❌ Скасувати", callback_data=CALLBACK_ADD_CANCEL),
            ]
        ]
    )
    await message.reply_text(
        service.messages.add_confirm_prompt(preview),
        reply_markup=keyboard,
    )
    return ADD_CONFIRM


async def add_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    query = update.callback_query
    if query is None:
        return ConversationHandler.END
    await query.answer()
    add_data: Dict[str, Any] = context.user_data.get(USER_DATA_ADD, {})
    if query.data == CALLBACK_ADD_CANCEL:
        context.user_data.pop(USER_DATA_ADD, None)
        await query.edit_message_text(service.messages.add_cancelled())
        return ConversationHandler.END
    try:
        view = await service.create_note(
            user_id=update.effective_user.id,
            chat_id=add_data.get("chat_id", update.effective_chat.id),
            tz_name=add_data["tz_name"],
            local_dt=add_data["local_dt"],
            text=add_data["text"],
        )
    except ValueError as exc:
        await query.edit_message_text(str(exc))
        return ConversationHandler.END
    context.user_data.pop(USER_DATA_ADD, None)
    await query.edit_message_text(service.messages.note_saved(view))
    await _maybe_forward(context, service, view, update.effective_user.username)
    return ConversationHandler.END


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    if update.message is None:
        return ConversationHandler.END
    if USER_DATA_ADD in context.user_data:
        context.user_data.pop(USER_DATA_ADD, None)
        await update.message.reply_text(service.messages.add_cancelled())
    elif USER_DATA_EDIT in context.user_data:
        context.user_data.pop(USER_DATA_EDIT, None)
        await update.message.reply_text(service.messages.edit_cancelled())
    else:
        await update.message.reply_text("Дію скасовано.")
    return ConversationHandler.END


async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    if USER_DATA_ADD in context.user_data or USER_DATA_EDIT in context.user_data:
        return
    user = update.effective_user
    pending = context.user_data.get(USER_DATA_QUICK)
    tz_name = await service.get_user_timezone(user.id)
    tz = ensure_timezone(tz_name)
    text = update.message.text or ""

    if pending:
        try:
            local_time = parse_time_input(text)
        except ParsingError as exc:
            await update.message.reply_text(str(exc))
            return
        local_dt = service.compose_local_datetime(
            tz_name=tz_name,
            day=pending["date"],
            clock=local_time,
        )
        try:
            view = await service.create_note(
                user_id=user.id,
                chat_id=update.effective_chat.id,
                tz_name=tz_name,
                local_dt=local_dt,
                text=pending["text"],
            )
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return
        context.user_data.pop(USER_DATA_QUICK, None)
        await update.message.reply_text(service.messages.quick_time_saved(view))
        await _maybe_forward(context, service, view, user.username)
        return

    try:
        parsed = parse_quick_note_input(text, tz)
    except ParsingError as exc:
        await update.message.reply_text(str(exc))
        return

    if parsed.needs_time:
        context.user_data[USER_DATA_QUICK] = {
            "date": parsed.local_date,
            "text": parsed.text,
        }
        await update.message.reply_text(
            service.messages.quick_time_request(parsed.text, parsed.local_date)
        )
        return

    local_dt = service.compose_local_datetime(
        tz_name=tz_name,
        day=parsed.local_date,
        clock=parsed.local_time,
    )
    try:
        view = await service.create_note(
            user_id=user.id,
            chat_id=update.effective_chat.id,
            tz_name=tz_name,
            local_dt=local_dt,
            text=parsed.text,
        )
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return
    await update.message.reply_text(service.messages.note_saved(view))
    await _maybe_forward(context, service, view, user.username)


async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    user_id = update.effective_user.id
    tz_name = await service.get_user_timezone(user_id)
    tz = ensure_timezone(tz_name)
    now_local = _now_in_tz(tz_name)
    arg = (context.args[0].lower() if context.args else "today")

    if arg in {"today", "сьогодні"}:
        start_day = end_day = now_local.date()
    elif arg in {"week", "тиждень"}:
        end_day = now_local.date()
        start_day = end_day - timedelta(days=6)
    else:
        try:
            start_day = end_day = parse_date_input(arg, tz)
        except ParsingError as exc:
            await update.message.reply_text(str(exc))
            return

    start_local = datetime.combine(start_day, time.min, tzinfo=tz)
    end_local = datetime.combine(end_day, time.max, tzinfo=tz)
    messages = await service.list_notes(
        user_id=user_id,
        tz_name=tz_name,
        start_local=start_local,
        end_local=end_local,
    )
    for chunk in messages:
        await update.message.reply_text(chunk)


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    if not context.args:
        await update.message.reply_text("Вкажіть ID нотатки після /delete.")
        return
    try:
        note_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID має бути числом.")
        return
    message = await service.delete_note(user_id=update.effective_user.id, note_id=note_id)
    await update.message.reply_text(message)


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if update.message is None:
        return
    user_id = update.effective_user.id
    tz_name = await service.get_user_timezone(user_id)
    tz = ensure_timezone(tz_name)
    arg = (context.args[0].lower() if context.args else "today")
    now_local = _now_in_tz(tz_name)

    if arg in {"today", "сьогодні"}:
        start_day = end_day = now_local.date()
        label = start_day.strftime("%Y-%m-%d")
    elif arg in {"week", "тиждень"}:
        end_day = now_local.date()
        start_day = end_day - timedelta(days=6)
        label = f"{start_day.strftime('%Y-%m-%d')} — {end_day.strftime('%Y-%m-%d')}"
    elif ".." in arg:
        try:
            start_day, end_day = parse_export_range(arg, tz)
        except ParsingError as exc:
            await update.message.reply_text(str(exc))
            return
        label = f"{start_day.strftime('%Y-%m-%d')} — {end_day.strftime('%Y-%m-%d')}"
    else:
        try:
            start_day = end_day = parse_date_input(arg, tz)
        except ParsingError as exc:
            await update.message.reply_text(str(exc))
            return
        label = start_day.strftime("%Y-%m-%d")

    start_local = datetime.combine(start_day, time.min, tzinfo=tz)
    end_local = datetime.combine(end_day, time.max, tzinfo=tz)
    await update.message.reply_text(service.messages.export_ready(label))
    result = await service.export_notes(
        user_id=user_id,
        tz_name=tz_name,
        start_local=start_local,
        end_local=end_local,
    )
    if result is None:
        await update.message.reply_text(service.messages.export_empty(label))
        return
    filename, data = result
    buffer = io.BytesIO(data)
    buffer.name = filename
    await update.message.reply_document(
        document=buffer,
        filename=filename,
        caption=service.messages.export_done(label),
    )


async def timezone_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    if update.message is None:
        return ConversationHandler.END
    await update.message.reply_text(service.messages.timezone_prompt())
    return TIMEZONE_SET


async def timezone_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    if update.message is None:
        return ConversationHandler.END
    tz_candidate = (update.message.text or "").strip()
    try:
        message = await service.set_user_timezone(update.effective_user.id, tz_candidate)
    except ValueError:
        await update.message.reply_text(service.messages.timezone_invalid())
        return TIMEZONE_SET
    await update.message.reply_text(message)
    return ConversationHandler.END


async def edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    if update.message is None:
        return ConversationHandler.END
    if not context.args:
        await update.message.reply_text("Вкажіть ID нотатки після /edit.")
        return ConversationHandler.END
    try:
        note_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID має бути числом.")
        return ConversationHandler.END
    view = await service.get_note_view(user_id=update.effective_user.id, note_id=note_id)
    if view is None:
        await update.message.reply_text(service.messages.note_not_found(note_id))
        return ConversationHandler.END
    tz_name = await service.get_user_timezone(update.effective_user.id)
    context.user_data[USER_DATA_EDIT] = {
        "note_id": note_id,
        "view": view,
        "tz_name": tz_name,
        "date": view.local_dt.date(),
        "time": view.local_dt.time(),
        "text": view.text,
    }
    await update.message.reply_text(service.messages.edit_intro(view))
    await update.message.reply_text(service.messages.edit_date_prompt())
    return EDIT_DATE


async def edit_receive_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    message = update.message
    if message is None:
        return EDIT_DATE
    data = context.user_data.get(USER_DATA_EDIT)
    if data is None:
        return ConversationHandler.END
    raw = (message.text or "").strip()
    if raw.lower() not in {"залишити", "skip"}:
        try:
            data["date"] = parse_date_input(raw, ensure_timezone(data["tz_name"]))
        except ParsingError as exc:
            await message.reply_text(str(exc))
            return EDIT_DATE
    await message.reply_text(service.messages.edit_time_prompt())
    return EDIT_TIME


async def edit_receive_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    message = update.message
    if message is None:
        return EDIT_TIME
    data = context.user_data.get(USER_DATA_EDIT)
    if data is None:
        return ConversationHandler.END
    raw = (message.text or "").strip()
    if raw.lower() not in {"залишити", "skip"}:
        try:
            data["time"] = parse_time_input(raw)
        except ParsingError as exc:
            await message.reply_text(str(exc))
            return EDIT_TIME
    await message.reply_text(service.messages.edit_text_prompt())
    return EDIT_TEXT


async def edit_receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    service = _service(context)
    message = update.message
    if message is None:
        return ConversationHandler.END
    data = context.user_data.get(USER_DATA_EDIT)
    if data is None:
        return ConversationHandler.END
    raw = (message.text or "").strip()
    if raw.lower() not in {"залишити", "skip"}:
        if not raw:
            await message.reply_text(service.messages.text_required())
            return EDIT_TEXT
        if len(raw) > MAX_NOTE_LENGTH:
            await message.reply_text(service.messages.text_too_long())
            return EDIT_TEXT
        data["text"] = raw
    original: NoteView = data["view"]
    tz_name = data["tz_name"]
    tz = ensure_timezone(tz_name)
    new_local_dt = datetime.combine(data["date"], data["time"], tzinfo=tz)
    local_dt_changed = new_local_dt != original.local_dt
    text_changed = data["text"] != original.text
    try:
        view = await service.update_note(
            user_id=update.effective_user.id,
            note_id=data["note_id"],
            tz_name=tz_name,
            new_local_dt=new_local_dt if local_dt_changed else None,
            new_text=data["text"] if text_changed else None,
        )
    except ValueError as exc:
        await message.reply_text(str(exc))
        return EDIT_TEXT
    context.user_data.pop(USER_DATA_EDIT, None)
    if view is None:
        await message.reply_text(service.messages.note_not_found(data["note_id"]))
    else:
        await message.reply_text(service.messages.edit_saved(view))
    return ConversationHandler.END


async def _maybe_forward(
    context: ContextTypes.DEFAULT_TYPE,
    service: TimePadService,
    view: NoteView,
    username: Optional[str],
) -> None:
    forward_chat = service.forward_chat_id
    if forward_chat is None:
        return
    try:
        await context.bot.send_message(
            chat_id=forward_chat,
            text=service.messages.forward_summary(view, username),
        )
    except Exception:  # pragma: no cover
        logger.exception("Failed to forward note to %s", forward_chat)

