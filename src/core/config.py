from pathlib import Path
from typing import Annotated

from pydantic import AnyHttpUrl, Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    SQLITE_PATH: Path = Path("data/hackaton.sqlite3")

    GIGAAM_PYTHON: Path | None = None
    GIGAAM_CACHE_DIR: Path = Path.home() / ".cache" / "gigaam"
    MATERIAL_VIDEO_MAX_BYTES: int = Field(default=512 * 1024 * 1024, gt=0)
    MATERIAL_TRANSCRIPTION_TIMEOUT_SECONDS: float = Field(default=900, gt=0)

    YANDEX_API_KEY: SecretStr = SecretStr("")
    YANDEX_FOLDER_ID: Annotated[str, StringConstraints(strip_whitespace=True)] = ""
    YANDEX_MODEL: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        "yandexgpt-5.1"
    )
    YANDEX_VISION_MODEL: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        "qwen3.6-35b-a3b"
    )
    YANDEX_BASE_URL: AnyHttpUrl = AnyHttpUrl("https://ai.api.cloud.yandex.net/v1")
    YANDEX_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    YANDEX_CRITERIA_MAX_TOKENS: int = Field(default=6000, gt=0)
    YANDEX_CRITERIA_TIMEOUT_SECONDS: float = Field(default=120.0, gt=0)
