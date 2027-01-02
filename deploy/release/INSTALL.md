# Installing and upgrading LUMINA (RHEL)

Each release is **code only**, unpacked into its own folder. All data lives in one
**central folder** that every release uses, so switching releases, or rolling back,
never moves data.

```
/opt/lumina/
  releases/
    lumina-0.10.0/       one folder per release (code + its own venv)
    lumina-0.48.1/
  current -> releases/lumina-0.48.1    the release that runs (a symlink)

/srv/lumina/             the central folder (LUMINA_HOME)
  config/lumina.env      database address and settings, kept across releases
  config/secret.key      encrypts the LLM key and tracker secrets (made on first use)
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

**Use the [setup guide](https://github.com/chundurisiddhu-droid/LogAnalysisAgentHarness/blob/main/docs/17-setup-guide.md)**
(`docs/17-setup-guide.md` in the repository). It has a check after every step, what to do when one fails, HTTPS, the
LLM key, trackers, backups and what only a person can give. Below is the short version for someone who has done it
before. It is for RHEL 9.4 or newer on x86_64; run it as root (`sudo -i`).

1. **Packages and the user:**

   ```bash
   dnf module enable -y postgresql:16
   dnf install -y python3.12 postgresql-server postgresql nginx unzip openssl policycoreutils-python-utils
   useradd --system --home-dir /srv/lumina --shell /sbin/nologin lumina
   install -d -o lumina -g lumina -m 755 /srv/lumina
   ```

2. **PostgreSQL with its data in the central folder** (or use a company PostgreSQL 16, then only
   the user and database):

   ```bash
   install -d -o postgres -g postgres -m 700 /srv/lumina/postgres
   semanage fcontext -a -t postgresql_db_t "/srv/lumina/postgres(/.*)?"
   restorecon -R /srv/lumina/postgres
   install -d /etc/systemd/system/postgresql.service.d
   printf '[Service]\nEnvironment=PGDATA=/srv/lumina/postgres\n' \
     > /etc/systemd/system/postgresql.service.d/lumina.conf
   systemctl daemon-reload
   postgresql-setup --initdb
   systemctl enable --now postgresql
   sudo -u postgres createuser --pwprompt lumina
   sudo -u postgres createdb --owner lumina --template template0 --encoding UTF8 lumina
   ```

   RHEL's `pg_hba.conf` may allow only `ident` over the network address. Then LUMINA can't sign in
   (`Ident authentication failed for user "lumina"`). Put these lines **above** the others and run
   `systemctl reload postgresql`:

   ```
   host lumina lumina 127.0.0.1/32 scram-sha-256
   host lumina lumina ::1/128      scram-sha-256
   ```

3. **Unpack and install the release** (`V` is the version in the name of the zip):

   ```bash
   V=0.48.1
   install -d /opt/lumina/releases
   unzip lumina-$V-linux-x86_64.zip -d /opt/lumina/releases/
   /opt/lumina/releases/lumina-$V/install.sh
   restorecon -R /opt/lumina
   ln -sfn /opt/lumina/releases/lumina-$V /opt/lumina/current
   ```

4. **Create the central folder** and fill in its config file:

   ```bash
   sudo -u lumina /opt/lumina/current/venv/bin/lumina init-home --home /srv/lumina
   chmod 750 /srv/lumina/{config,data,logs,backups}
   vi /srv/lumina/config/lumina.env
   ```

   Set `LUMINA_DATABASE_URL` (with the password of step 2), `LUMINA_ADMIN_PASSWORD` for the first start
   (10 characters or more) and `LUMINA_PUBLIC_URL`. **LLM keys and tracker passwords don't go here**, see step 7.

5. **Start it.** LUMINA speaks plain HTTP, so with a reverse proxy in front it should listen on this machine
   only. The drop-in file does that, and stays when a release brings a new `lumina.service`:

   ```bash
   cp /opt/lumina/current/lumina.service /etc/systemd/system/
   install -d /etc/systemd/system/lumina.service.d
   cat > /etc/systemd/system/lumina.service.d/local.conf <<'EOT'
   [Service]
   ExecStart=
   ExecStart=/opt/lumina/current/venv/bin/lumina serve --host 127.0.0.1 --port 8000
   EOT
   systemctl daemon-reload && systemctl enable --now lumina
   curl http://127.0.0.1:8000/api/v1/health
   sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina status
   ```

6. **HTTPS:** a reverse proxy on the same server. The nginx file is in the setup guide, step 7. Without
   buffering, without a limit on the body size, with a read timeout of an hour, or uploads, live steps and MCP
   break. SELinux needs `setsebool -P httpd_can_network_connect 1`.

7. **Sign in** at `/admin` with the ID `admin` and the password of step 4, and **add the LLM endpoint**, for example the company's LLM proxy, under *Models*, *Endpoints*: address, key, API
   style and where the cost is in each response, then its models under *Models*, and **Test**. The key
   is stored encrypted with `config/secret.key`. Until then, a model with the
   provider **Demo** shows the agent's steps without an LLM.
   Then remove `LUMINA_ADMIN_PASSWORD` from the config file; it was only for the first start.

8. **Python sandbox (optional).** The agent runs Python only in a
   container: build the image once on a machine with internet access and load it
   on the server, as `sandbox/README.md` in the release explains, then pick Podman
   in LUMINA Admin, *Python scripts*, *Where scripts run*, and **Test the sandbox**. Until then the sandbox
   is off and the agent works without Python.

9. **MCP (optional).** AI assistants such as Claude Code use LUMINA at
   `https://<server>/mcp`. In LUMINA Admin, *MCP keys*, make a key for each person
   (it is shown once, with the command for Claude Code). The people find how to connect and what to
   say in the web app, under *MCP guide*. With company sign-in on, everyone makes their own key there.

10. **Decision model (optional).** A small model can read big tool results
    before the agent does. Add it under *Models* (switch it off there if
    engineers shouldn't pick it for investigations), then choose it there under
    *Decision model*. It starts by only watching: nothing is hidden from the agent until
    you turn that on for a project. Until a model is chosen, nothing is checked.

## Upgrade

Read the notes of the new release first. LUMINA is down for a minute or two; investigations that are
running continue afterwards from their last step.

```bash
NEW=0.48.1                                      # the version of the new zip
unzip lumina-$NEW-linux-x86_64.zip -d /opt/lumina/releases/
/opt/lumina/releases/lumina-$NEW/install.sh
restorecon -R /opt/lumina
readlink /opt/lumina/current                    # remember the old one, for a rollback
systemctl stop lumina
sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/releases/lumina-$NEW/venv/bin/lumina migrate
ln -sfn /opt/lumina/releases/lumina-$NEW /opt/lumina/current
systemctl start lumina
sleep 15; curl http://127.0.0.1:8000/api/v1/health    # shows the new version
```

**To 0.21 or newer from 0.20 or older:** everyone who looks after LUMINA or a project now signs in with an ID *and* a password. The
passwords you have go on working, with these IDs. Since 0.43 no page names them, so tell the people who use them:

| Password until now | ID |
|--------------------|----|
| LUMINA Admin | `admin` |
| Project Admin of the project `ABC` | `abc-admin` |
| Graph Manager of the project `ABC` | `abc-graph` |

Whoever was signed in signs in once more. Then give each person an ID of their own (LUMINA Admin, *People*, *Add a person*), sign in with
yours, and remove the three kinds of *Shared* IDs.

**To 0.44 or newer:** nothing to do, and the keys for AI assistants go on working. While company sign-in is off, LUMINA Admins make them as before; with it on, everyone who signed in can make
their own on the page *MCP guide*. If only LUMINA Admins should: LUMINA Admin, *MCP keys*, *Who makes the keys*. Assistants see new tools after a restart: `rate_root_cause` is new, `add_fta` is
gone, and `start_investigation` always runs the one flow.

**To 0.43 or newer:** LUMINA Admins, Project Admins and Graph Managers log in once more, now on one page: the button *Admin login* at the top of LUMINA. The
role decides what opens. A login counts in all tabs for 12 hours. IDs and passwords stay the same. The page no longer names the *Shared* IDs (`admin`, `abc-admin`, `abc-graph` for
the project `ABC`): give everyone who still uses one an ID of their own first, or tell them the ID.

**To 0.40 or newer:** nothing changes for anyone. Project access is new and off (LUMINA Admin, *Company sign-in*, *Project access*). It can be switched on only
once company sign-in is on. When and how: docs/17-setup-guide.md in the repository, step 16.

**To 0.38 or newer:** nothing changes until you turn on the source code for a project (LUMINA Admin, *Projects*, the project, *Source code*). An HTML report template of your own
doesn't show implementation gaps until you add them; what to add is in docs/19-report-template.md in the repository.

**To 0.37 or newer:** nobody picks RCA, RCA + FTA or FTA any more: LUMINA picks the stages of one flow from the files. Investigations and reports
that exist stay as they are, and so do the live report templates. The default agent of a project is gone. To compare the older agents with the one flow,
switch on *Let people pick an older agent* in the *Settings* of a project. Scripts that send an `agent` go on working; it has no effect
without that switch, and none at all over MCP since 0.44.

**To 0.26 or newer:** LUMINA Admin has a new menu. *Models and limits* and *Decision model* are now *Models*, *Agent setup* is *Skills and
instructions*, *Script approvals* and *Python sandbox* are *Python scripts*, and what belongs to one project is on that project's page. Old
addresses lead to the new ones, and the search box above the menu knows the old names.

`lumina migrate` prints the backup it made, if the database had to change. If it fails, nothing was
switched: start the old release again and read the message. Keep the old release folder until you
are happy with the new one.

## Roll back

```bash
OLD=0.11.0                                      # the release to go back to
systemctl stop lumina
ln -sfn /opt/lumina/releases/lumina-$OLD /opt/lumina/current
systemctl start lumina
```

**From 0.12 back to 0.11 or older:** first set the default agent of every project to RCA or RCA + FTA (LUMINA Admin,
*Projects*). Older releases don't know the agent FTA. The database stays the same between 0.11 and 0.12.

**From 0.16 or newer back to 0.15 or older, with company sign-in on:** first run
`sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina sign-in off`. Older releases can't sign anyone in
and would let nobody in.

**From 0.17 or newer back to 0.16, with company sign-in on:** people keep signing in, but roles by name don't exist there, so the passwords of
the LUMINA Admin and of the projects count again. Whoever you blocked can get in again if the backup below is older than that.

**From 0.47 or newer back to 0.46:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file. A zip that was split into parts is a list of single files there again; one that was put together before stays usable.

**From 0.40 or newer back to 0.39:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file. There, everyone opens every project again.
If project access was ever on, take away the role *User* first, while LUMINA is stopped. 0.39 doesn't know it, and its page *People* fails:

```bash
sudo -u lumina psql lumina -c "DELETE FROM person_roles WHERE role = 'user'"
```

Those people have to get access again after the next upgrade. To keep it, copy the table first (`sudo -u lumina pg_dump -t person_roles lumina > person_roles.sql`).

**From 0.38 or newer back to 0.37:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file. The agent there reads only the code graph. Reports stay as they are.
Don't continue an investigation there that cites source code: 0.37 refuses those citations. LUMINA's copies of the source code stay on the disk.

**From 0.37 or newer back to 0.36:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file. Reports of the one flow stay
readable there, but 0.36 doesn't know this agent: don't continue such an investigation there, start a new one. Projects have the default agent from before the update again.

**From 0.29 or newer back to an older one:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file. A log
that was marked as a good run is an ordinary log there, and the agent takes its lines for lines of the failure. So don't continue an
investigation with a good run there.

**From 0.28 or newer back to an older one:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config
file. An investigation that was run again shows there as several, one for each run, and the dashboard counts each.

**From 0.27 or newer back to an older one:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config
file. Comments that LUMINA posted stay in the tickets; the older release doesn't show who posted them.

**From 0.23 or newer back to 0.22:** it starts on the newer database with `LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file, and
files that were added to an investigation stay there. Let the running investigations finish first: a file that the agent hasn't
read yet stays unread in 0.22.

**From 0.20 or newer back to 0.19 or older:** the older release reads the Jira and RTC login that each project had before the
upgrade to 0.20. Where a login was changed since, or a project was added, enter it there again under *Tracker and files*.

**From 0.21 or newer back to 0.20 or older:** the one password for all LUMINA Admins and the two of each project count
again, as they were before the upgrade, also when they were changed or removed since. It starts on the newer database with
`LUMINA_ALLOW_NEWER_SCHEMA=true` in the config file, and nothing is lost: when you upgrade again, the IDs that people got are still there.

If the old release refuses to start because the newer one changed the database, restore the backup
taken before that upgrade. **Everything done since the upgrade is lost**, so ask first:

```bash
ls -t /srv/lumina/backups/                      # the newest one called ...-before-<newer version>.sql.gz
systemctl stop lumina
sudo -u postgres dropdb lumina
sudo -u postgres createdb --owner lumina --template template0 --encoding UTF8 lumina
gunzip -c /srv/lumina/backups/<that file> | sudo -u lumina psql -q lumina
systemctl start lumina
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

`lumina backup` saves the database into `/srv/lumina/backups/`; LUMINA does it by itself only before a schema
change. Back up the whole central folder (without `postgres/`) and those dumps every night, to another disk. The
setup guide, step 14, has the script and the timer, and how to test a restore. **Keep `config/secret.key` with the
database backup:** without it the LLM key, tracker passwords and tokens stored in the database can't be read, and
the LUMINA Admin has to enter them again. Windows install steps come later (plan phase 9).
