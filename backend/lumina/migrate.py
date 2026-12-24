"""Database schema: status, a guard against older releases, backup, and upgrade.

Releases share one database in the central folder. Each release ships the
migrations it knows. Three rules keep that safe:

- A release never runs on a database that a *newer* release has already changed,
  unless LUMINA_ALLOW_NEWER_SCHEMA is set (only for additive migrations).
- Before a release changes the schema, the database is backed up into
  ``$LUMINA_HOME/backups``, so a rollback can restore it.
- Only one process migrates at a time (a PostgreSQL advisory lock).
"""

import gzip
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import create_engine, make_url, text

from lumina import __version__

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_LOCK_ID = 7_274_801  # any fixed number; all LUMINA processes use the same one

log = logging.getLogger("lumina.migrate")


class NewerSchemaError(RuntimeError):
    pass


@dataclass(frozen=True)
class SchemaStatus:
    current: str | None  # revision in the database (None = empty database)
    head: str  # newest revision this release knows
    known: bool  # this release knows the database's revision

    @property
    def up_to_date(self) -> bool:
        return self.current == self.head

    @property
    def newer_than_release(self) -> bool:
        return self.current is not None and not self.known


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def status(database_url: str) -> SchemaStatus:
    script = ScriptDirectory.from_config(alembic_config(database_url))
    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()
    try:
        known = current is None or script.get_revision(current) is not None
    except CommandError:
        known = False
    return SchemaStatus(current=current, head=script.get_current_head() or "", known=known)


def check_not_newer(state: SchemaStatus, *, allow_newer: bool) -> None:
    if state.newer_than_release and not allow_newer:
        raise NewerSchemaError(
            f"This release ({__version__}) knows the database schema up to revision "
            f"{state.head}, but the database is at {state.current}: a newer release has "
            "already changed it. Start the newer release again, or restore the backup taken "
            "before that release's upgrade (see $LUMINA_HOME/backups). If the newer release's "
            "changes were only additions, LUMINA_ALLOW_NEWER_SCHEMA=true lets this one start."
        )


def backup(database_url: str, backups_dir: Path, *, label: str) -> Path:
    """Dump the database with pg_dump into the central folder's backups (gzip'd SQL)."""
    pg_dump = shutil.which("pg_dump")
    if pg_dump is None:
        raise RuntimeError(
            "pg_dump was not found, so the database can't be backed up. Install the "
            "PostgreSQL client tools, or set LUMINA_MIGRATE_ON_START=false and back up yourself."
        )
    url = make_url(database_url)
    env = {**os.environ}
    if url.password:
        env["PGPASSWORD"] = url.password
    args = [pg_dump, "--no-owner", "--dbname", url.database or ""]
    if url.host:
        args += ["--host", url.host]
    if url.port:
        args += ["--port", str(url.port)]
    if url.username:
        args += ["--username", url.username]
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = backups_dir / f"lumina-db-{stamp}-{label}.sql.gz"
    # Stream pg_dump straight into the gzip file: the database can be large.
    with (
        tempfile.TemporaryFile() as errors,
        gzip.open(target, "wb") as out,
        subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=errors) as proc,
    ):
        assert proc.stdout is not None
        shutil.copyfileobj(proc.stdout, out)
        returncode = proc.wait()
        errors.seek(0)
        message = errors.read().decode(errors="replace").strip()
    if returncode != 0:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"pg_dump failed: {message}")
    return target


def upgrade(database_url: str, revision: str = "head", *, home: Path | None = None) -> None:
    """Apply migrations under an advisory lock, so two processes never migrate at once.

    ``home`` is the central folder, for a migration that needs the key in it (0017)."""
    cfg = alembic_config(database_url)
    cfg.attributes["home"] = home
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": MIGRATION_LOCK_ID})
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, revision)
    finally:
        engine.dispose()


def bring_up_to_date(
    database_url: str, home: Path, *, allow_newer: bool, make_backup: bool = True
) -> Path | None:
    """Check, back up if there is something to change, then migrate. Returns the backup.

    ``home`` is the central folder: the backup goes to its ``backups``."""
    state = status(database_url)
    check_not_newer(state, allow_newer=allow_newer)
    if state.up_to_date or state.newer_than_release:
        return None
    saved = None
    if make_backup and state.current is not None:  # an empty database needs no backup
        saved = backup(database_url, home / "backups", label=f"before-{__version__}")
        log.warning("Database backed up to %s before the schema change.", saved)
    upgrade(database_url, home=home)
    return saved
