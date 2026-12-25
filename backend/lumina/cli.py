"""Server commands. Run them with LUMINA_HOME pointing at the central folder.

lumina init-home            create the central folder and its config file
lumina status               release, central folder, database schema, running releases
lumina migrate              back up the database, then bring its schema up to date
lumina backup               back up the database now
lumina set-admin-password   make or reset a login (ID and password) that opens LUMINA Admin
lumina sign-in off          switch company sign-in off, when nobody can get in
lumina serve                run LUMINA (API and web app)
"""

import argparse
import getpass
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import inspect, select

from lumina import __version__, db, logs, migrate, releases
from lumina.config import config_file, load_settings
from lumina.errors import Invalid
from lumina.home import ensure_layout, write_config_template
from lumina.models import ReleaseHeartbeat
from lumina.services import logins, sign_in


def _settings(args: argparse.Namespace):
    overrides = {"home": Path(args.home)} if getattr(args, "home", None) else {}
    settings = load_settings(**overrides)
    db.init(settings.database_url)
    return settings


def _init_home(args: argparse.Namespace) -> int:
    settings = _settings(args)
    ensure_layout(settings.home)
    written = write_config_template(settings.home, args.database_url or settings.database_url)
    print(f"Central folder ready: {settings.home.resolve()}")
    if written:
        print(f"Edit {written} (database address, first admin password).")
    else:
        print(f"Kept the existing {config_file(settings.home)}.")
    return 0


def _status(args: argparse.Namespace) -> int:
    settings = _settings(args)
    print(f"Release:        {__version__}")
    print(f"Central folder: {settings.home.resolve()}")
    cfg = config_file(settings.home)
    print(f"Config file:    {cfg} ({'found' if cfg.is_file() else 'missing'})")
    print(f"Log file:       {logs.file_path(settings)}")
    try:
        state = migrate.status(settings.database_url)
    except Exception as exc:  # report, don't crash: this is a diagnostic command
        print(f"Database:       not reachable ({exc.__class__.__name__}: {exc})")
        return 1
    if state.newer_than_release:
        schema = f"{state.current}, NEWER than this release ({state.head})"
    elif state.up_to_date:
        schema = f"{state.current} (up to date)"
    else:
        schema = f"{state.current or 'empty'}, needs {state.head}: run `lumina migrate`"
    print(f"Database:       {schema}")
    if inspect(db.get_engine()).has_table("release_heartbeats"):
        cutoff = datetime.now(UTC) - timedelta(seconds=settings.heartbeat_seconds * 3)
        with db.get_sessionmaker()() as session:
            alive = list(
                session.scalars(select(ReleaseHeartbeat).where(ReleaseHeartbeat.last_seen > cutoff))
            )
        running = ", ".join(f"{h.version} on {h.host} (process {h.pid})" for h in alive)
        print(f"Running now:    {running or 'nothing'}")
    if inspect(db.get_engine()).has_table("app_settings"):
        with db.get_sessionmaker()() as session:
            print(f"Sign-in:        company sign-in is {sign_in.get_config(session).mode}")
    return 0


def _migrate(args: argparse.Namespace) -> int:
    settings = _settings(args)
    try:
        releases.guard(settings)  # never change the schema under a running older release
        saved = migrate.bring_up_to_date(
            settings.database_url,
            settings.home,
            allow_newer=settings.allow_newer_schema,
            make_backup=not args.no_backup,
        )
    except (migrate.NewerSchemaError, releases.OtherReleaseRunning) as exc:
        print(exc, file=sys.stderr)
        return 1
    if saved:
        print(f"Backup before the change: {saved}")
    print("Database is up to date.")
    return 0


def _backup(args: argparse.Namespace) -> int:
    settings = _settings(args)
    saved = migrate.backup(
        settings.database_url, settings.backups_dir, label=f"manual-{__version__}"
    )
    print(f"Backup saved: {saved}")
    return 0


def _set_admin_password(args: argparse.Namespace) -> int:
    settings = _settings(args)
    try:
        releases.guard(settings)
        migrate.bring_up_to_date(
            settings.database_url, settings.home, allow_newer=settings.allow_newer_schema
        )
    except (migrate.NewerSchemaError, releases.OtherReleaseRunning) as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass(f"New password for the ID {args.id}: ")
        if getpass.getpass("Type it again: ") != password:
            print("The two passwords are different. Nothing changed.", file=sys.stderr)
            return 1
    with db.get_sessionmaker()() as session:
        try:
            login = logins.set_admin(
                session, args.id, password, actor="server console", name=args.name
            )
        except Invalid as exc:
            print(exc, file=sys.stderr)
            return 1
        session.commit()
        print(f"Saved. Sign in to LUMINA Admin with the ID {login.login_id} and this password.")
        print("Earlier sign-ins with this ID have ended.")
    return 0


def _sign_in(args: argparse.Namespace) -> int:
    _settings(args)
    with db.get_sessionmaker()() as session:
        before = sign_in.get_config(session).mode
        sign_in.set_mode(session, args.position, actor="server console", role="lumina_admin")
        session.commit()
    if before == "off":
        print("Company sign-in was off already.")
        return 0
    print("Company sign-in is off, at once and without a restart. Its settings are kept.")
    print("LUMINA is open to everyone on the network again: people type their name.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import os

    import uvicorn

    if args.home:  # the app reads its settings itself when uvicorn imports it
        os.environ["LUMINA_HOME"] = str(Path(args.home).resolve())

    # LUMINA's log setup instead of uvicorn's; logs.RequestLog writes the request lines.
    logs.setup(load_settings())
    uvicorn.run(
        "lumina.main:app",
        host=args.host,
        port=args.port,
        proxy_headers=True,
        log_config=None,
        access_log=False,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lumina", description=f"LUMINA {__version__} server commands"
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, func, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--home", help="Central folder (default: $LUMINA_HOME)")
        p.set_defaults(func=func)
        return p

    p = add("init-home", _init_home, "Create the central folder and its config file")
    p.add_argument("--database-url", help="Written into the new config file")
    add("status", _status, "Show release, central folder and database state")
    p = add("migrate", _migrate, "Back up the database, then bring its schema up to date")
    p.add_argument("--no-backup", action="store_true", help="Skip the backup (not advised)")
    add("backup", _backup, "Back up the database into the central folder now")
    p = add("set-admin-password", _set_admin_password, "Make or reset a login for LUMINA Admin")
    p.add_argument("--id", default=logins.FIRST_ID, help="The ID (default: %(default)s)")
    p.add_argument("--name", help="The person's name, for a new ID")
    p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
    p = add("sign-in", _sign_in, "Switch company sign-in (SSO) off")
    p.add_argument("position", choices=["off"], help="The other positions are in LUMINA Admin")
    p = add("serve", _serve, "Run LUMINA (API and web app)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
