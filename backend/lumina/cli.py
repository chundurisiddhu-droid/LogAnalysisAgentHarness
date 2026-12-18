"""Command line: `lumina migrate`, `lumina set-admin-password`, `lumina serve`."""

import argparse
import getpass
import sys

from lumina import admin_auth, migrate
from lumina.config import get_settings
from lumina.db import get_sessionmaker


def _set_admin_password(args: argparse.Namespace) -> int:
    settings = get_settings()
    migrate.upgrade(settings.database_url)
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("New LUMINA Admin password: ")
        if getpass.getpass("Type it again: ") != password:
            print("The two passwords are different. Nothing changed.", file=sys.stderr)
            return 1
    with get_sessionmaker()() as db:
        try:
            admin_auth.set_password(db, password, actor="server console")
        except admin_auth.PasswordTooShort as exc:
            print(exc, file=sys.stderr)
            return 1
        db.commit()
    print("LUMINA Admin password saved. Every admin sign-in has ended.")
    return 0


def _migrate(_: argparse.Namespace) -> int:
    migrate.upgrade(get_settings().database_url)
    print("Database is up to date.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("lumina.main:app", host=args.host, port=args.port, proxy_headers=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lumina", description="LUMINA server commands")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("set-admin-password", help="Set or reset the LUMINA Admin password")
    p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
    p.set_defaults(func=_set_admin_password)

    p = sub.add_parser("migrate", help="Bring the database schema up to date")
    p.set_defaults(func=_migrate)

    p = sub.add_parser("serve", help="Run the API (and the web app if LUMINA_WEB_DIR is set)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
