# LUMINA backend

FastAPI app `lumina`: the REST API under `/api/v1`, LUMINA Admin under `/api/v1/admin`,
and the built web app (shipped inside the release's wheel). See the repository README to run it.
Code only: every piece of data goes to the central folder (`LUMINA_HOME`) or the database.

| Module | Holds |
|--------|-------|
| `lumina/main.py` | App factory, start-up (migrations, first admin password), web app serving |
| `lumina/api/` | Routes: `public.py` (health, me, projects, models), `admin.py` (sign-in, projects, models, audit) |
| `lumina/services/` | Business logic used by the routes (and later by MCP and workers) |
| `lumina/identity.py` | Typed name (`X-Lumina-User`, URL-encoded) and admin tokens |
| `lumina/models.py` | Tables. Migrations in `lumina/migrations/` (Alembic) |
| `lumina/config.py`, `lumina/home.py` | Settings; the central folder (`LUMINA_HOME`) and its `config/lumina.env` |
| `lumina/migrate.py` | Schema status, guard against newer schemas, `pg_dump` backup, locked upgrade |
| `lumina/releases.py` | Release history, heartbeats, one release at a time |
| `lumina/cli.py` | `lumina init-home`, `status`, `migrate`, `backup`, `set-admin-password`, `serve` |

New migration after changing `models.py`:

```bash
LUMINA_DATABASE_URL=... alembic revision --autogenerate -m "what changed"
```
