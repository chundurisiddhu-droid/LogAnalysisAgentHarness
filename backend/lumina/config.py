"""Settings, read from environment variables (prefix ``LUMINA_``)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LUMINA_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://lumina:lumina@localhost:5432/lumina"
    data_dir: Path = Path("./data")

    # Used only on the very first start, when no LUMINA Admin password is stored yet.
    # Afterwards the stored (hashed) password wins; change it with `lumina set-admin-password`.
    admin_password: str | None = None
    admin_session_hours: int = 12

    # Folder with the built web app (frontend/dist). Served at / when it exists.
    web_dir: Path | None = None

    # Run Alembic migrations when the app starts.
    migrate_on_start: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
