# Installing and upgrading LUMINA (RHEL)

Each release is **code only**, unpacked into its own folder. All data lives in one
**central folder** that every release uses, so switching releases, or rolling back,
never moves data.

```
/opt/lumina/
  releases/
    lumina-0.1.0/        one folder per release (code + its own venv)
    lumina-0.2.0/
  current -> releases/lumina-0.2.0     the release that runs (a symlink)

/srv/lumina/             the central folder (LUMINA_HOME)
  config/lumina.env      database address and settings, kept across releases
  config/secret.key      encrypts tracker passwords and tokens (made on first use)
  data/                  graphs, ticket downloads, workspaces, reports, admin files
  backups/               a database backup before every schema change
  logs/lumina.log        LUMINA's own log; older ones are lumina.log.1, .2, ...
  postgres/              PostgreSQL's data folder (optional, see step 2)
```

The paths are examples. Use the same ones in `lumina.service` if you change them.
Release folders can be named `v1`, `v2`… instead: rename the folder **before**
running `install.sh`.

## Rules that keep the data safe

- **One release at a time.** A release refuses to start while another release is
  still running on the same data. Stop the old one first.
- **Backup before a schema change.** `lumina migrate` (and a start with
  `LUMINA_MIGRATE_ON_START=true`) backs up the database into `/srv/lumina/backups/`
  before it changes anything.
- **An older release won't run on a newer schema.** After a rollback, restore the
  backup taken before the newer release's upgrade (below). Releases whose changes
  were only additions say so in their notes; then the older release may run with
  `LUMINA_ALLOW_NEWER_SCHEMA=true`.

## First install

1. **Prerequisites** (on RHEL 9 run `sudo dnf module enable -y postgresql:16` first):

   ```bash
   sudo dnf install -y python3.12 postgresql-server postgresql unzip
   sudo useradd --system --home-dir /srv/lumina --shell /sbin/nologin lumina
   sudo mkdir -p /srv/lumina && sudo chown lumina:lumina /srv/lumina
   ```
2. **PostgreSQL with its data in the central folder** (or use a company PostgreSQL
   and skip this step):

   ```bash
   sudo mkdir -p /srv/lumina/postgres && sudo chown postgres:postgres /srv/lumina/postgres
   sudo chmod 700 /srv/lumina/postgres
   sudo semanage fcontext -a -t postgresql_db_t "/srv/lumina/postgres(/.*)?"
   sudo restorecon -R /srv/lumina/postgres
   sudo systemctl edit postgresql      # add:  [Service]
                                       #       Environment=PGDATA=/srv/lumina/postgres
   sudo postgresql-setup --initdb
   sudo systemctl enable --now postgresql
   sudo -u postgres createuser --pwprompt lumina
   sudo -u postgres createdb --owner lumina lumina
   ```

3. **Unpack and install the release:**

   ```bash
   sudo mkdir -p /opt/lumina/releases
   sudo unzip lumina-0.1.0-linux-x86_64.zip -d /opt/lumina/releases/
   sudo /opt/lumina/releases/lumina-0.1.0/install.sh
   sudo ln -sfn /opt/lumina/releases/lumina-0.1.0 /opt/lumina/current
   ```

4. **Create the central folder** and fill in its config file:

   ```bash
   sudo -u lumina /opt/lumina/current/venv/bin/lumina init-home --home /srv/lumina \
     --database-url 'postgresql+psycopg://lumina:PASSWORD@localhost:5432/lumina'
   sudo -u lumina vi /srv/lumina/config/lumina.env   # set LUMINA_ADMIN_PASSWORD for the first start
   ```

5. **Start it:**

   ```bash
   sudo cp /opt/lumina/current/lumina.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now lumina
   sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina status
   ```

   LUMINA answers on port 8000. Remove `LUMINA_ADMIN_PASSWORD` from the config file
   once you have signed in to LUMINA Admin.

6. **Connect the LLM proxy** in LUMINA Admin, Models and limits: address, key, API
   style and where the cost is in each response, then **Test** with a model. The key
   is stored encrypted with `config/secret.key`. Until then, a model with the
   provider **Demo** shows the agent's steps without an LLM. The agent's workspace
   for each investigation is `data/investigations/<id>/` in the central folder.

7. **Python sandbox (optional, from 0.6.0).** The agent runs Python only in a
   container: build the image once on a machine with internet access and load it
   on the server, as `sandbox/README.md` in the release explains, then pick Podman
   in LUMINA Admin, Python sandbox, and **Test the sandbox**. Until then the sandbox
   is off and the agent works without Python.

8. **MCP (optional, from 0.8.0).** AI assistants such as Claude Code use LUMINA at
   `https://<server>/mcp`. In LUMINA Admin, *MCP keys*, make a key for each person
   (it is shown once, with the command for Claude Code). Behind a reverse proxy, pass
   `/mcp` through unbuffered with the `Authorization` header, and set
   `LUMINA_PUBLIC_URL=https://<server>` in `config/lumina.env` so the links in MCP
   answers are right. More in docs/11-mcp-server.md in the repository.

9. **Decision model (optional, from 0.9.0).** A small model can read big tool results
   before the agent does. Add it under *Models and limits* (switch it off there if
   engineers shouldn't pick it for investigations), then choose it in LUMINA Admin,
   *Decision model*. It starts by only watching: nothing is hidden from the agent until
   you turn that on for a project. Until a model is chosen, nothing is checked.

## Upgrade (for example 0.1.0 to 0.2.0)

```bash
sudo unzip lumina-0.2.0-linux-x86_64.zip -d /opt/lumina/releases/
sudo /opt/lumina/releases/lumina-0.2.0/install.sh
sudo systemctl stop lumina
sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/releases/lumina-0.2.0/venv/bin/lumina migrate
sudo ln -sfn /opt/lumina/releases/lumina-0.2.0 /opt/lumina/current
sudo systemctl start lumina
```

`lumina migrate` prints the backup it made. Keep the old release folder until you
are happy with the new one.

## Roll back (for example 0.2.0 to 0.1.0)

```bash
sudo systemctl stop lumina
sudo ln -sfn /opt/lumina/releases/lumina-0.1.0 /opt/lumina/current
sudo systemctl start lumina
```

If 0.1.0 refuses to start because 0.2.0 changed the database, restore the backup
taken before that upgrade (changes made while 0.2.0 ran are lost):

```bash
sudo -u postgres dropdb lumina && sudo -u postgres createdb --owner lumina lumina
gunzip -c /srv/lumina/backups/lumina-db-<time>-before-0.2.0.sql.gz | sudo -u lumina psql -q lumina
sudo systemctl start lumina
```

## When something goes wrong

LUMINA writes what it does, and every crash with its traceback, to
`/srv/lumina/logs/lumina.log` (from 0.10.1; `journalctl -u lumina` has the same lines).
Search it for the investigation's id (it is in the page's address) or for the request id
in an error message:

```bash
grep -A60 '<id>' /srv/lumina/logs/lumina.log
```

The file rotates by itself. Its level and size are settings in `config/lumina.env`; see
docs/13-security-and-operations.md in the repository. LUMINA must be able to write to
`/srv/lumina/logs/`.

## Backups

`lumina backup` saves the database into `/srv/lumina/backups/`. Back up the whole
central folder (`/srv/lumina`, without `postgres/`) and those database dumps every
night. **Keep `config/secret.key` with the database backup:** without it the
tracker passwords and tokens stored in the database can't be read, and the LUMINA
Admin has to enter them again. Windows install steps come later (plan phase 9).
