"""Settings.

LUMINA keeps code and data apart. A release (v1, v2, ...) is only code, unpacked into its
own folder. Everything that must survive an upgrade lives in one **central folder**,
``LUMINA_HOME``: the config file, graphs, ticket downloads, workspaces, reports, backups
and logs. The database lives there too when PostgreSQL's data folder is put inside it.

Settings come from, in order of priority: environment variables (prefix ``LUMINA_``),
then ``$LUMINA_HOME/config/lumina.env``, then the defaults below.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LUMINA_", extra="ignore")

    # The central folder. Every release of LUMINA reads and writes here.
    home: Path = Path("./lumina-home")

    database_url: str = "postgresql+psycopg://lumina:lumina@localhost:5432/lumina"

    # Used only while nobody can sign in to LUMINA Admin: it makes the login with the ID "admin".
    # Afterwards the stored (hashed) password wins; reset it with `lumina set-admin-password`.
    admin_password: str | None = None
    admin_session_hours: int = 12

    # Folder with the built web app. By default the copy shipped inside this release.
    web_dir: Path | None = None

    # Bring the database up to date when the app starts (with a backup first).
    migrate_on_start: bool = True
    # Start even if a newer release has already changed the database. Only for
    # releases whose migrations were additive; see docs/14-roadmap.md.
    allow_newer_schema: bool = False
    # Refuse to start while a different release is still running on the same data.
    single_release_check: bool = True
    heartbeat_seconds: int = 30

    # Background work (downloads, looking inside archives, preparing inputs). 0 = none
    # in this process (tests run jobs themselves).
    job_workers: int = 3
    # Agent turns running at once (NF-2: 6 investigations). 0 = none in this process.
    agent_workers: int = 6

    # Limits on the files that go to the agent, counted after unpacking (NF-3, F-30).
    max_file_bytes: int = 2 * 1024**3
    max_investigation_bytes: int = 5 * 1024**3
    # Limits on what users may upload and on looking inside archives (zip bombs).
    max_upload_bytes: int = 20 * 1024**3
    archive_max_depth: int = 5
    archive_max_entries: int = 100_000
    # Nested archives are unpacked into the cache to list them; at most this big each.
    archive_max_inner_bytes: int = 8 * 1024**3
    # Code graphs (phase 5): the uploaded zip, and graph.json inside it once unzipped.
    max_graph_upload_bytes: int = 5 * 1024**3
    max_graph_json_bytes: int = 200 * 1024**3
    # Where the job that builds the code graphs puts new ones, one folder per project. Empty:
    # new-graphs in the central folder. Used only once LUMINA Admin has switched it on.
    new_graphs_dir: Path | None = None
    # "Fetch details" reuses a ticket fetched less than this many seconds ago.
    ticket_cache_seconds: int = 300
    # The address people open LUMINA at (https://lumina.example.com), for links in MCP
    # answers. Empty: taken from the request (behind a proxy: X-Forwarded-Host/-Proto).
    public_url: str = ""

    # LUMINA's own log, logs/lumina.log (lumina/logs.py). DEBUG adds the web app's files and
    # health checks. When the file reaches log_file_mb it becomes lumina.log.1, and so on;
    # log_files_kept older ones stay (by default at most about 400 MB together).
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_file_mb: int = Field(default=20, ge=1)
    log_files_kept: int = Field(default=20, ge=1)

    @field_validator("new_graphs_dir", mode="before")
    @classmethod
    def _none_if_empty(cls, value: object) -> object:
        return value or None

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @property
    def config_dir(self) -> Path:
        return self.home / "config"

    @property
    def data_dir(self) -> Path:
        return self.home / "data"

    @property
    def incoming_graphs_dir(self) -> Path:
        return self.new_graphs_dir or self.home / "new-graphs"

    @property
    def backups_dir(self) -> Path:
        return self.home / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    def resolved_web_dir(self) -> Path | None:
        candidate = self.web_dir or PACKAGE_DIR / "web"
        return candidate if (candidate / "index.html").is_file() else None


def config_file(home: Path) -> Path:
    return home / "config" / "lumina.env"


def load_settings(**overrides: object) -> Settings:
    """Read the environment, then the config file in the central folder."""
    home = Path(str(overrides.get("home") or os.environ.get("LUMINA_HOME", "./lumina-home")))
    env_file = config_file(home)
    return Settings(_env_file=env_file if env_file.is_file() else None, **overrides)


@lru_cache
def get_settings() -> Settings:
    return load_settings()
