from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALE_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://ale:ale@localhost:5432/ale"
    new_items_per_day: int = 20
    # When on, each new item is randomly scheduled by FSRS or SM-2.
    # When off, new items use FSRS; items already assigned keep their scheduler.
    experiment_enabled: bool = True
    # Writes questions when an API key is set. See ale.content.llm for known prices.
    generation_model: str = "claude-opus-5-6"
    # Built frontend to serve; unset in development, where Vite serves it.
    static_dir: Path | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
