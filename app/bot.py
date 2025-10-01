from __future__ import annotations

import asyncio
import logging

from telegram.ext import ApplicationBuilder

from .config import load_settings
from .db import create_engine, create_session_factory, init_db
from .handlers import register_handlers
from .services import TimePadService

logger = logging.getLogger(__name__)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = load_settings()
    token = settings.telegram_bot_token.get_secret_value()

    engine = create_engine(settings.database_url)
    await init_db(engine)
    session_factory = create_session_factory(engine)

    service = TimePadService(
        session_factory,
        forward_chat_id=settings.forward_chat_id,
    )

    application = ApplicationBuilder().token(token).build()
    register_handlers(application, service)

    logger.info("Starting bot")
    await application.initialize()
    await application.start()
    await application.updater.start_polling()
    await application.updater.idle()
    await application.stop()
    await application.shutdown()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
