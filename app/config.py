from __future__ import annotations

from functools import lru_cache
import logging
from typing import Optional

from pydantic import Field, SecretStr
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    telegram_bot_token: SecretStr = Field(..., alias="TELEGRAM_BOT_TOKEN")
    database_url: str = Field("sqlite+aiosqlite:///./timepad.db", alias="DATABASE_URL")
    forward_chat_id: Optional[int] = Field(default=None, alias="FORWARD_CHAT_ID")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("forward_chat_id", mode="before")
    @classmethod
    def _parse_forward_chat_id(cls, value: Optional[str]) -> Optional[int]:
        if value in (None, "", "null", "None"):
            return None
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("FORWARD_CHAT_ID must be an integer") from exc

    def masked_token(self) -> str:
        secret = self.telegram_bot_token.get_secret_value()
        if len(secret) <= 4:
            return "***"
        return f"{secret[:4]}***"


@lru_cache(maxsize=1)
def load_settings() -> Settings:
    settings = Settings()
    logger.info(
        "Config loaded (db=%s, forward_chat_id=%s)",
        settings.database_url,
        settings.forward_chat_id,
    )
    return settings
