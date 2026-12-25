"""The central folder (LUMINA_HOME): its layout and the config file template."""

import os
from pathlib import Path

from lumina.config import config_file

LAYOUT = {
    "config": "lumina.env (settings) and secret.key (encrypts tracker passwords)",
    "data": "Everything LUMINA stores besides the database",
    "data/graphs": "Code graph versions and their indexes (phase 5)",
    "data/files": "Ticket attachments and uploads, stored once by SHA-256, and their contents",
    "data/uploads": "Uploads that are still arriving",
    "data/investigations": "One workspace per investigation: its input files, later its run",
    "data/reports": "Report versions as HTML (phase 4)",
    "data/trash": "Files being deleted; empty unless a delete was cut off",
    "data/admin": "Agent files, skills and scripts from LUMINA Admin (phase 6)",
    "backups": "Database backups, one before every schema change",
    "logs": "LUMINA's own log: lumina.log, then lumina.log.1 (older), lumina.log.2, ...",
}

CONFIG_TEMPLATE = """\
# LUMINA settings. Every release reads this file from the central folder,
# so it stays the same when you switch between releases.
# Environment variables with the same name win over this file.

# PostgreSQL. Its data folder can live in this central folder too.
LUMINA_DATABASE_URL={database_url}

# Only used on the very first start, when nobody can sign in to LUMINA Admin yet: the password
# (at least 10 characters) of the first login, which has the ID admin. Remove it afterwards.
LUMINA_ADMIN_PASSWORD=

# Bring the database up to date when LUMINA starts (a backup is made first).
LUMINA_MIGRATE_ON_START=true

# The address people open LUMINA at, for links in MCP answers (for example
# https://lumina.example.com). Empty: taken from each request.
LUMINA_PUBLIC_URL=

# How much LUMINA writes to logs/lumina.log: DEBUG, INFO, WARNING or ERROR.
LUMINA_LOG_LEVEL=INFO
"""

README = """\
LUMINA central folder
=====================

Every LUMINA release (v1, v2, v3, ...) is only code. All data lives here, so you
can switch between releases, or roll back, without moving anything.

{layout}

Do not put release folders inside this folder.
Back up config/secret.key together with the database: without it, the tracker
passwords and tokens stored in the database can't be read.
"""


def ensure_layout(home: Path) -> None:
    for sub in LAYOUT:
        (home / sub).mkdir(parents=True, exist_ok=True)
    readme = home / "README.txt"
    if not readme.exists():
        lines = "\n".join(f"  {name + '/':22} {text}" for name, text in LAYOUT.items())
        readme.write_text(README.format(layout=lines))


def write_config_template(home: Path, database_url: str) -> Path | None:
    """Write config/lumina.env if it doesn't exist. Returns its path if written."""
    path = config_file(home)
    if path.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONFIG_TEMPLATE.format(database_url=database_url))
    if os.name == "posix":
        path.chmod(0o600)  # it holds the database password
    return path
