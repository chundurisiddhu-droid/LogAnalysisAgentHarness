"""Encrypts the secrets stored in the database: of trackers, the LLM proxy and the company
sign-in. Also what LUMINA hands out and must recognise again (:func:`seal`).

The key lives in the central folder (``config/secret.key``), not in the database, so a
database dump alone doesn't reveal the service accounts' tokens and passwords. Back the
key up with the database.
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEY_FILE = "secret.key"


class SecretUnreadable(Exception):
    pass


def key_path(home: Path) -> Path:
    return home / "config" / KEY_FILE


def _load_or_create_key(home: Path) -> bytes:
    path = key_path(home)
    if path.is_file():
        return path.read_bytes().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another process created it first
        return path.read_bytes().strip()
    with os.fdopen(fd, "wb") as f:
        f.write(key + b"\n")
    return key


def encrypt(home: Path, secret: str) -> str:
    return Fernet(_load_or_create_key(home)).encrypt(secret.encode()).decode()


def decrypt(home: Path, token: str) -> str:
    path = key_path(home)
    if not path.is_file():
        raise SecretUnreadable(f"{path} is missing, so the stored tracker secret can't be read.")
    try:
        return Fernet(path.read_bytes().strip()).decrypt(token.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise SecretUnreadable(
            f"The stored tracker secret doesn't match {path}. Enter the secret again."
        ) from exc


def seal(home: Path, text: str) -> str:
    """Text that leaves LUMINA (in a cookie or a link) and comes back: nobody else can read it,
    change it or make one."""
    return encrypt(home, text)


def unseal(home: Path, token: str, max_age: int) -> str | None:
    """What was sealed at most ``max_age`` seconds ago, or None if it isn't ours or too old."""
    path = key_path(home)
    if not path.is_file():
        return None
    try:
        return Fernet(path.read_bytes().strip()).decrypt(token.encode(), ttl=max_age).decode()
    except (InvalidToken, ValueError):
        return None
