# LUMINA backend

FastAPI app `lumina`: the REST API under `/api/v1`, LUMINA Admin under `/api/v1/admin`,
and (when `LUMINA_WEB_DIR` is set) the built web app. See the repository README to run it.

| Module | Holds |
|--------|-------|
| `lumina/main.py` | App factory, start-up (migrations, first admin password), web app serving |
| `lumina/api/` | Routes: `public.py` (health, me, projects, models), `admin.py` (sign-in, projects, models, audit) |
| `lumina/services/` | Business logic used by the routes (and later by MCP and workers) |
| `lumina/identity.py` | Typed name (`X-Lumina-User`, URL-encoded) and admin tokens |
| `lumina/models.py` | Tables. Migrations in `lumina/migrations/` (Alembic) |
| `lumina/cli.py` | `lumina serve`, `lumina migrate`, `lumina set-admin-password` |

New migration after changing `models.py`:

```bash
LUMINA_DATABASE_URL=... alembic revision --autogenerate -m "what changed"
```
