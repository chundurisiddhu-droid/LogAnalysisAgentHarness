# 17 – Setup guide

For whoever puts LUMINA on the company server for the first time: a person, or an AI
model working for one. It assumes you have never seen this project. Follow it from top to
bottom; every step says how to check it and what to do when the check fails.

It covers release **0.48.4** on **RHEL 9.4 or newer, x86_64**. The release's own
[INSTALL.md](../deploy/release/INSTALL.md) is the short version, and the one to use for
**upgrades and rollbacks**. To change LUMINA's code, read [18](18-adding-a-feature.md).

**What has been tried.** On 22 Dec 2026 the commands of steps 3 to 10 and 14 were run in this order,
from an empty machine to a restored backup. That machine was a Linux container, not RHEL, with
stand-ins for systemd, SELinux, the firewall and the LLM endpoints. The parts nobody has tried for real are marked **[not tried]** and listed in [What has never been tried](#what-has-never-been-tried).
Expect small surprises there, and write down what you find.

## What you are setting up

One process on one server. It serves the web app, the REST API and the MCP server, and runs
the agent.

```
 browsers, AI assistants ──HTTPS──> nginx :443 ──> LUMINA 127.0.0.1:8000 ──> LLM endpoints
                                                     │     │                 Jira / RTC
                                          PostgreSQL ┘     └ /srv/lumina (files, config, logs)
```

- **Code** is in `/opt/lumina/releases/lumina-<version>/`; `/opt/lumina/current` points to
  the one that runs. **All data** is in the central folder `/srv/lumina`.
- LUMINA has **no login**: people type their name. Whoever can open the page can read every
  investigation. It belongs on the internal network only. Only LUMINA Admins, and the
  Project Admins and Graph Managers of projects, sign in, each with an ID and a password.
  Company sign-in (SSO) can be switched on later ([16](#16-company-sign-in-optional)).
- LUMINA speaks plain HTTP. nginx in front of it does HTTPS.

| What | Where it is set | Not in |
|------|-----------------|--------|
| Database address, first admin password, ports of call, limits, log | `/srv/lumina/config/lumina.env` ([all settings](#all-settings)) | LUMINA Admin |
| **LLM endpoints** (addresses and keys), models | LUMINA Admin, *Models*, *Endpoints*. The keys are stored encrypted in the database | the env file |
| Jira and RTC addresses and secrets | LUMINA Admin, *Jira and RTC*. Stored encrypted | the env file |
| MCP keys, sandbox, agent setup, decision model | LUMINA Admin | the env file |

So there is **no `OPENAI_API_KEY` or similar** to fill in. LUMINA ignores such variables.

## Rules while you work

1. **Never let a secret appear in your output.** Keys and passwords live in files under
   `/root/lumina-setup`, and commands read them from there. Don't `cat` those files, don't
   put a secret on a command line, and don't repeat one in chat. If one does appear, say so
   and have it replaced.
2. **The repository is public.** Don't commit or push company hostnames, addresses, names,
   keys, certificates, logs, tickets or code graphs, also not in a commit message, an issue
   or a test. What you learn about this server goes in the [handover note](#15-hand-over),
   which stays on the server.
3. **Ask for what only a person can give** (next section). Don't invent an address, a
   version or a limit. Everything else, decide and write down.
4. **Don't switch protection off to get further:** not TLS checks (`verify_tls`), not
   SELinux, not the firewall. The fix for each is in this guide.
5. **Don't edit the installed code** in `/opt/lumina`. A code change goes through the
   repository, its tests and a new release zip ([18](18-adding-a-feature.md)).
6. **Ask before you delete** a database, a file under `/srv/lumina`, or anything you did not
   create.

## What only a person can give

Ask for all of these at once, before you start. The steps say where each is used.

| # | What | Used in | Without it |
|---|------|---------|------------|
| 1 | Root on the server (`sudo`), and that LUMINA may be installed there | all | stop |
| 2 | The name people will open, for example `lumina.example.com`, and its DNS entry | 7 | use the server's own name |
| 3 | TLS certificate and private key for that name (F-31: already issued) | 7 | no HTTPS, so no real use |
| 4 | Each LLM endpoint, for example the company's LLM proxy: address, API style (Azure OpenAI, OpenAI or Anthropic), API version (Azure only), a key, and the **deployment name and context window** of each model | 9 | the demo model works |
| 5 | Where the endpoint reports the cost of a call: a field in the answer or a header. A sample answer shows it | 9 | tokens are counted, cost stays empty |
| 6 | The company's CA certificate, if an endpoint, Jira or RTC use one | 9, 10 | `Connection error` |
| 7 | The projects: key (2 to 16 letters and digits), name, Jira or RTC | 10 | use the demo project |
| 8 | Jira or RTC: address, login type, a **service account** and its token or password | 10 | upload logs by hand |
| 9 | A `graph.json` zip per project from the pinned Graphify build, the date and version of its code | 11 | the agent works from logs only |
| 10 | Where backups go: another disk or server, and how long to keep them | 14 | they stay on the same disk, which is not a backup |
| 11 | An outgoing web proxy, if the server needs one to reach any of the above | 6 | — |
| 12 | Who keeps the LUMINA Admin password and the handover note | 15 | — |

**How the person hands over a secret.** On the server, once for each file (`llm-key`,
`tracker-secret`): run this, paste the secret, press Enter, then Ctrl-D.

```bash
sudo install -d -m 700 /root/lumina-setup
sudo sh -c 'umask 077; cat > /root/lumina-setup/llm-key'
```

## 1. Check the server

Run the rest of this guide as root, in one shell, from the setup folder:

```bash
sudo -i
install -d -m 700 /root/lumina-setup; cd /root/lumina-setup      # only root can look in here
umask 022                                     # the user lumina must be able to read /opt/lumina

cat /etc/redhat-release; uname -m             # RHEL 9.4 or newer, x86_64
nproc; free -g; df -h /srv /opt               # see below
getenforce                                    # Enforcing is fine
stat -fc %T /sys/fs/cgroup                    # cgroup2fs (only the sandbox needs it)
ss -ltnp | grep -E ':(80|443|5432|8000)\b'    # who already uses these ports
systemctl list-unit-files | grep -Ei 'nginx|httpd|postgres|podman'
timedatectl | grep -i 'synchronized'          # yes: log times are compared with it
```

- **Size.** LUMINA itself is small. The space goes to log files (up to 5 GB unpacked for an
  investigation, and an index about 2.7 times the size of its logs) and code graphs.
  A guess to start with: 8 cores, 32 GB RAM, 500 GB on a **local** disk for
  `/srv`. Not a network share: SQLite files live there.
- **A port is taken:** if 80 or 443 belongs to another web server, add LUMINA to that one
  (step 7) rather than installing nginx. For 8000, pick another port in step 6.
- **PostgreSQL is already there** for something else: don't touch its data folder. Create the
  user and database of step 4 in it, if it is version 16.
- The first answers to the server questions SV-1 to SV-9 in
  [15](15-open-questions.md#f-27-server-and-podman-questions) come from here. Put them in the
  handover note, not in the repository.

## 2. Get the release zip

Either download it: on GitHub, *Actions*, the newest green *CI* run on `main`, artifact
**`lumina-release`** (needs a GitHub sign-in; kept for 30 days). Or build it on any Linux
machine with internet access, Node 22 and Python 3.12:

```bash
git clone https://github.com/chundurisiddhu-droid/LogAnalysisAgentHarness.git
cd LogAnalysisAgentHarness
python3.12 -m venv /tmp/build && /tmp/build/bin/python deploy/release/build.py
ls -lh dist/            # lumina-<version>-linux-x86_64.zip, about 54 MB
```

The zip holds every Python package it needs, so the server needs no internet for LUMINA.
Copy it to `/root/lumina-setup/` on the server.

## 3. Install the packages and the release

```bash
dnf module enable -y postgresql:16         # RHEL 9
dnf install -y python3.12 postgresql-server postgresql nginx unzip jq openssl rsync \
  policycoreutils-python-utils
python3.12 --version; psql --version       # 3.12.x and 16.x

useradd --system --home-dir /srv/lumina --shell /sbin/nologin lumina
install -d -o lumina -g lumina -m 755 /srv/lumina
install -d /opt/lumina/releases

V=0.48.4                                   # the version in the zip's name
unzip -q lumina-$V-linux-x86_64.zip -d /opt/lumina/releases/
/opt/lumina/releases/lumina-$V/install.sh
restorecon -R /opt/lumina
ln -sfn /opt/lumina/releases/lumina-$V /opt/lumina/current
```

**Check:** `/opt/lumina/current/venv/bin/lumina --version` prints the version.

- *No matching packages for python3.12 or the module:* the RHEL version is older than 9.4, or
  the server can't reach its package source. Ask the person who runs the server.
- *`install.sh` can't find a matching package in `wheels`:* the machine is not x86_64, or
  Python is not 3.12.
- Don't rename or move the release folder afterwards. Its Python environment has the path in
  it. `lumina` needs `/srv/lumina` to be 755, so that PostgreSQL can reach its own folder
  inside.

## 4. PostgreSQL

With its data in the central folder, where Siddhu wants all data to be. (With a company PostgreSQL 16, skip to
*User and database*, and ask its owner to run those lines.)

```bash
install -d -o postgres -g postgres -m 700 /srv/lumina/postgres
semanage fcontext -a -t postgresql_db_t "/srv/lumina/postgres(/.*)?"
restorecon -R /srv/lumina/postgres
install -d /etc/systemd/system/postgresql.service.d
cat > /etc/systemd/system/postgresql.service.d/lumina.conf <<'EOT'
[Service]
Environment=PGDATA=/srv/lumina/postgres
EOT
chmod 644 /etc/systemd/system/postgresql.service.d/lumina.conf
systemctl daemon-reload
postgresql-setup --initdb
systemctl enable --now postgresql
```

*User and database* (the password is made here and never shown):

```bash
openssl rand -hex 24 > db-password
sudo -u postgres createuser lumina
printf "ALTER ROLE lumina PASSWORD '%s';\n" "$(cat db-password)" | sudo -u postgres psql -q
sudo -u postgres createdb --owner lumina --template template0 --encoding UTF8 lumina
```

**Let LUMINA sign in with that password.** RHEL's own rules may say `ident` for connections
over the network address, which refuses every password. Put two lines above them:

```bash
HBA=$(sudo -u postgres psql -Atc 'show hba_file')
grep -q '^host lumina lumina' "$HBA" || sed -i \
  '1i host lumina lumina 127.0.0.1/32 scram-sha-256\nhost lumina lumina ::1/128 scram-sha-256' "$HBA"
systemctl reload postgresql
```

**Check:** this prints `UTF8`.

```bash
PGPASSWORD=$(cat db-password) psql -h localhost -U lumina -d lumina -Atc 'show server_encoding'
```

- *`SQL_ASCII`:* the database was made without `--encoding UTF8` on a server without a language setting. LUMINA
  can't use it (`cannot use a string pattern on a bytes-like object`). While it is empty: `dropdb`, then the
  `createdb` line above.
- *`Ident authentication failed for user "lumina"`:* the two lines are missing, or below the
  `ident` lines. The first line that matches wins.
- *`password authentication failed`:* run the `ALTER ROLE` line again.
- *PostgreSQL doesn't start:* `journalctl -u postgresql -n 50`. "Permission denied" on
  `/srv/lumina/postgres` is SELinux or the folder's owner: repeat `semanage`, `restorecon`
  and `ls -ldZ /srv/lumina/postgres`.

## 5. The central folder and the env file

```bash
sudo -u lumina /opt/lumina/current/venv/bin/lumina init-home --home /srv/lumina
openssl rand -hex 12 > admin-password
cat > /srv/lumina/config/lumina.env <<EOT
LUMINA_DATABASE_URL=postgresql+psycopg://lumina:$(cat db-password)@localhost:5432/lumina
LUMINA_ADMIN_PASSWORD=$(cat admin-password)
LUMINA_MIGRATE_ON_START=true
LUMINA_PUBLIC_URL=https://lumina.example.com
LUMINA_LOG_LEVEL=INFO
EOT
chmod 750 /srv/lumina/{config,data,logs,backups}
```

Put the real name in `LUMINA_PUBLIC_URL` (no slash at the end). The password in
`LUMINA_DATABASE_URL` must be URL-encoded if you didn't make it with the line above
(`@` is `%40`, `/` is `%2F`).

**Check:**

```bash
ls -l /srv/lumina/config/lumina.env        # -rw------- lumina lumina
sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina status
```

`status` shows the release, the config file as *found*, and the database as *empty, needs
0019*. If the file belongs to root, `chown lumina:lumina` it; LUMINA can't read it otherwise.

### All settings

These are all the settings there are. The five above are enough. Leave out what you don't
change; each line is `NAME=value` in `config/lumina.env`, and a restart applies it. An
environment variable with the same name wins over the file.

| Setting | Default | What it does |
|---------|---------|--------------|
| `LUMINA_DATABASE_URL` | local `lumina` | PostgreSQL 16, always starting with `postgresql+psycopg://` |
| `LUMINA_ADMIN_PASSWORD` | empty | The password of the first LUMINA Admin, whose ID is `admin`; 10 characters or more. Used only while no LUMINA Admin has an ID. Remove it after step 8 |
| `LUMINA_PUBLIC_URL` | empty | The address people open, for links in MCP answers and in comments that LUMINA posts to tickets. Empty: taken from each request |
| `LUMINA_MIGRATE_ON_START` | `true` | Update the database schema at start, after a backup |
| `LUMINA_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `LUMINA_LOG_FILE_MB`, `LUMINA_LOG_FILES_KEPT` | 20, 20 | Size of `logs/lumina.log` before a new one starts, and how many older ones stay |
| `LUMINA_ADMIN_SESSION_HOURS` | 12 | How long an admin sign-in lasts |
| `LUMINA_AGENT_WORKERS` | 6 | Investigations the agent works on at once |
| `LUMINA_JOB_WORKERS` | 3 | Downloads, unpacking and graph checks at once |
| `LUMINA_MAX_FILE_BYTES` | 2 GiB | Largest single log file, unpacked. All sizes are in bytes |
| `LUMINA_MAX_INVESTIGATION_BYTES` | 5 GiB | All files of one investigation, unpacked |
| `LUMINA_MAX_UPLOAD_BYTES` | 20 GiB | Largest upload or download |
| `LUMINA_ARCHIVE_MAX_DEPTH`, `LUMINA_ARCHIVE_MAX_ENTRIES`, `LUMINA_ARCHIVE_MAX_INNER_BYTES` | 5, 100000, 8 GiB | Limits when opening archives |
| `LUMINA_MAX_GRAPH_UPLOAD_BYTES`, `LUMINA_MAX_GRAPH_JSON_BYTES` | 5 GiB, 200 GiB | Code graph: the zip, and `graph.json` inside it |
| `LUMINA_NEW_GRAPHS_DIR` | `new-graphs` in the central folder | Where new code graphs come in by themselves, one folder per project. Used only once that is [switched on](#new-code-graphs-by-themselves). On the same disk as the central folder a graph is only renamed, from another one it is copied |
| `LUMINA_TICKET_CACHE_SECONDS` | 300 | A ticket fetched again within this time is not asked from Jira or RTC |
| `LUMINA_ALLOW_NEWER_SCHEMA` | `false` | Only for a rollback, see [INSTALL.md](../deploy/release/INSTALL.md) |
| `LUMINA_SINGLE_RELEASE_CHECK`, `LUMINA_HEARTBEAT_SECONDS` | `true`, 30 | Refuse to start beside another release. Leave them |
| `LUMINA_WEB_DIR` | empty | For development only |

Two are **not** read from this file. `LUMINA_HOME` says where the file is, so it is in the
systemd unit. `LUMINA_SANDBOX_ALLOW_PROCESS` lets scripts run without a sandbox, for tests:
never set it on a server.

## 6. Start LUMINA

nginx reaches LUMINA on this machine, so LUMINA should listen only there. Changes to the
service go into a drop-in file, because an upgrade may bring a new `lumina.service`.

```bash
cp /opt/lumina/current/lumina.service /etc/systemd/system/
install -d /etc/systemd/system/lumina.service.d
cat > /etc/systemd/system/lumina.service.d/local.conf <<'EOT'
[Service]
ExecStart=
ExecStart=/opt/lumina/current/venv/bin/lumina serve --host 127.0.0.1 --port 8000
EOT
chmod 644 /etc/systemd/system/lumina.service /etc/systemd/system/lumina.service.d/local.conf
restorecon -R /etc/systemd/system
systemctl daemon-reload
systemctl enable --now lumina
```

If the server reaches an LLM endpoint, Jira or RTC only through a web proxy, add these two lines
to the same file, not to `lumina.env`, which knows only `LUMINA_…` names:

```
Environment=HTTPS_PROXY=http://webproxy.example.com:3128
Environment=NO_PROXY=localhost,127.0.0.1,lumina.example.com,.example.com
```

**Check** (the first start takes up to a minute, because it creates the tables):

```bash
sleep 20; curl -sS http://127.0.0.1:8000/api/v1/health; echo    # {"status":"ok", ...}
sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina status
systemctl status lumina --no-pager; tail -n 30 /srv/lumina/logs/lumina.log
```

- *`status=203/EXEC` in `systemctl status`:* the path is wrong, or SELinux refuses it. Check
  `ls -lZ /opt/lumina/current/venv/bin/lumina`, run `restorecon -R /opt/lumina`, and look at
  `ausearch -m avc -ts recent`.
- *It restarts every 30 seconds:* the reason is the last traceback in the log, or in
  `journalctl -u lumina -n 80`. Mostly the database address, see step 4.
- *"another release is still running":* wait 90 seconds after a crash. If it stays, an old
  process is alive: `lumina status` names it.
- *`pg_dump was not found`, or `server version mismatch`:* install the PostgreSQL 16 client
  (`dnf install postgresql`). LUMINA won't change a schema without a backup.

## 7. HTTPS with nginx

Put the certificate (with its chain) and the key in RHEL's own folders, so SELinux lets nginx
read them:

```bash
install -m 644 lumina.crt /etc/pki/tls/certs/lumina.crt
install -m 600 lumina.key /etc/pki/tls/private/lumina.key
restorecon -R /etc/pki/tls

cat > /etc/nginx/conf.d/lumina.conf <<'EOT'
server {
    listen 80;
    server_name lumina.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name lumina.example.com;

    ssl_certificate     /etc/pki/tls/certs/lumina.crt;
    ssl_certificate_key /etc/pki/tls/private/lumina.key;

    client_max_body_size 0;          # LUMINA has its own limits
    proxy_request_buffering off;     # uploads of several GB go straight through
    proxy_buffering off;             # live steps and MCP answers must not wait
    proxy_read_timeout 1h;
    proxy_send_timeout 1h;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
EOT
chmod 644 /etc/nginx/conf.d/lumina.conf
sed -i 's/lumina\.example\.com/THE-REAL-NAME/' /etc/nginx/conf.d/lumina.conf
setsebool -P httpd_can_network_connect 1
nginx -t && systemctl enable --now nginx && systemctl reload nginx
firewall-cmd --permanent --add-service=http --add-service=https && firewall-cmd --reload
```

Already have Apache or another reverse proxy? It needs the same five things: no limit on the
body size, no buffering in either direction, a read timeout of an hour, the `Host` and
`X-Forwarded-*` headers, and the `Authorization` header passed on. It must run on the same
server, because LUMINA trusts `X-Forwarded-*` only from `127.0.0.1`.

**Check**, from another computer in the company network:

```bash
curl -sS https://lumina.example.com/api/v1/health      # the same answer, no certificate error
curl -sSI http://lumina.example.com/ | head -3         # 301 to https
```

and open the page in a browser: it asks for a name.

- *502 Bad Gateway:* LUMINA is still starting (wait 10 seconds), is down (step 6), or
  SELinux blocks nginx (`setsebool` above; `ausearch -m avc -ts recent`).
- *Certificate error:* the certificate file must hold the server's certificate first, then the
  ones between it and the company CA.
- *Works on the server, not from outside:* the firewall, or DNS.
- *`curl` on the server answers 403 or times out:* it went to the web proxy. Add the name to
  `NO_PROXY`.

## 8. Sign in to LUMINA Admin and try it without an LLM

Everything in LUMINA Admin can be done in the browser at `https://lumina.example.com/admin`, or
with `curl` as here. These helpers keep the secrets out of the command line:

```bash
URL=https://lumina.example.com; B=$URL/api/v1
printf 'X-Lumina-User: LUMINA%%20setup\n' > headers       # the name in the audit log
jq -n --rawfile p admin-password '{login_id: "admin", password: ($p | rtrimstr("\n"))}' |
  curl -sS -H @headers -H 'Content-Type: application/json' -d @- $B/auth/login > session.json
printf 'Authorization: Bearer %s\n' "$(jq -r .token session.json)" >> headers; rm session.json
api() { curl -sS -H @headers -H 'Content-Type: application/json' "$@"; echo; }
api $B/admin/session                                       # who you are, and until when
```

In the browser, click *Admin login* and log in with the ID `admin` and that password. LUMINA asks for your name as well when this browser has none, because several people can use this ID. The login lasts 12 hours. After 10 wrong passwords
the ID is blocked for 15 minutes. `admin` is only for the setup: people get IDs of their own in step 13.

**Take the first password out of the env file now.** It is stored (hashed) in the database, and
the file `admin-password` stays until step 15:

```bash
sed -i '/^LUMINA_ADMIN_PASSWORD=/d' /srv/lumina/config/lumina.env
```

Forgot it later? `sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina
set-admin-password` on the server sets a new one for the ID `admin`.

**Run a whole investigation with the demo model and the demo tracker.** Nothing leaves the
server, and it proves the database, files, workers, nginx and MCP:

```bash
MODEL=$(api -d '{"name":"Demo","deployment":"demo","provider":"demo","context_window":400000}' \
  $B/admin/models | jq -r .id)
DEMO=$(api -d '{"name":"Demo tickets","tracker_type":"jira","mode":"demo"}' $B/admin/trackers | jq -r .id)
api -d "{\"key\":\"TRY\",\"name\":\"Setup check\",\"tracker_id\":\"$DEMO\",\"default_model_id\":\"$MODEL\"}" \
  $B/admin/projects | jq .tracker.mode      # "demo"

api -d '{"user_name":"LUMINA setup","note":"setup check"}' $B/admin/mcp-keys > mcp-key.json
printf 'Authorization: Bearer %s\n' "$(jq -r .key mcp-key.json)" > mcp-headers
MCP_KEY_ID=$(jq -r .id mcp-key.json); rm mcp-key.json
mcp() { # mcp <tool> '<arguments as JSON>'
  jq -nc --arg n "$1" --argjson a "$2" \
    '{jsonrpc:"2.0",id:1,method:"tools/call",params:{name:$n,arguments:$a}}' |
  curl -sS -H @mcp-headers -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' -d @- $URL/mcp |
  jq '.result.structuredContent // .result.content[0].text // .'
}
mcp fetch_ticket '{"project":"TRY","ticket":"TRY-1"}' | jq '{key, summary}'
INV=$(mcp start_investigation '{"project":"TRY","ticket":"TRY-1","wait_seconds":60}' | jq -r .id)
wait_for() { # wait_for <investigation id>: until it is done, or needs someone
  until S=$(mcp get_status "{\"investigation_id\":\"$1\"}" | jq -r .status)
        [[ $S =~ ^(completed|failed|cancelled|waiting)$ ]]; do sleep 5; done; echo "$S"
}
wait_for "$INV"
mcp get_report "{\"investigation_id\":\"$INV\"}"
```

**Check:** it ends with `completed` within seconds, and `get_report` has a root cause. Open the link in
it in a browser: the report, the steps and the input files are there, and while a new one runs, its
steps appear without a reload.

- *`files_not_ready`:* call `start_investigation` again.
- *The steps appear all at once at the end:* a proxy is buffering, see step 7.
- *It fails:* `grep -A60 "$INV" /srv/lumina/logs/lumina.log`. See
  [Finding out what went wrong](13-security-and-operations.md#finding-out-what-went-wrong).

## 9. The LLM endpoints and their keys

An endpoint is an address where LUMINA calls models, with its key: the company's LLM proxy, a gateway for Claude, or another one. There can be
several ([09](09-analysis-engine.md#llm-endpoints)). Do this step for each. **LUMINA sends parts of logs, tickets and code there**, so add only those that the
company allows for that.

**First check the endpoint without LUMINA**, so that you know which side a problem is on. LUMINA
needs an *Azure OpenAI* or *OpenAI* style chat completions address, or Anthropic's *Messages API* ([below](#claude-over-the-messages-api)), with **tool calling**. It
always asks for the whole answer at once (`stream: false`).

```bash
LLM=https://llm-proxy.example.com            # what comes before /openai/deployments/
DEPLOYMENT=the-deployment-name; VERSION=2024-10-21
CA=/etc/pki/tls/certs/ca-bundle.crt          # RHEL's list of trusted CAs
printf 'api-key: %s\n' "$(cat llm-key)" > llm-headers
cat > llm-check.json <<EOT
{"model": "$DEPLOYMENT", "stream": false,
 "messages": [{"role": "user", "content": "Use the tool to search the logs for: timeout"}],
 "tools": [{"type": "function", "function": {"name": "log_search",
   "description": "Search the logs", "parameters": {"type": "object",
   "properties": {"query": {"type": "string"}}, "required": ["query"]}}}]}
EOT
curl -sS --cacert $CA -H @llm-headers -H 'Content-Type: application/json' -d @llm-check.json \
  -D llm-answer-headers -o llm-answer.json -w 'HTTP %{http_code} in %{time_total} s\n' \
  "$LLM/openai/deployments/$DEPLOYMENT/chat/completions?api-version=$VERSION"
jq '{tool_calls: .choices[0].message.tool_calls, usage, everything_else: del(.choices, .usage)}' llm-answer.json
grep -i cost llm-answer-headers
```

For the *OpenAI* style, the address is `$LLM/chat/completions` and the header is
`Authorization: Bearer <key>` instead of `api-key: <key>`. For an address that needs no API version, leave out `?api-version=$VERSION`.

**Gemini and others** are often offered in the *OpenAI* style at an address that has the model's name in it, such as
`https://llm.example.com/google/v1/endpoints/the-deployment-name/openapi`. Take all of it as `LLM` for this check. In LUMINA, `{deployment}` stands for the name.

Three things must be right: `HTTP 200`, a `tool_calls` entry named `log_search`, and `usage`
with token numbers. Then look for the cost.

| You see | It means |
|---------|----------|
| `SSL certificate problem` | The endpoint uses the company CA. Copy its certificate to `/etc/pki/ca-trust/source/anchors/`, run `update-ca-trust`, try again |
| `Could not resolve host`, `Connection refused`, a timeout | Address, DNS, firewall or web proxy. Not a LUMINA problem |
| 401 or 403 | The key, or the header it goes in |
| 404 | The deployment name, the API version, or the part of the address before `/openai` |
| 200 from Gemini 3 or later, but no `extra_content` in `tool_calls` | The gateway drops Gemini's signature. LUMINA then sends a value that Google names for this. If investigations still fail with `thought_signature`, the gateway drops that too, and the people who run it have to pass it on |
| 400 that names `/v1/responses` | The model takes tools only over the Responses API. LUMINA goes there by itself; see below whether the endpoint serves it |
| Another 400 that mentions `tools` | This model or gateway has no tool calling. LUMINA can't work with it |
| 200, but text instead of `tool_calls` | Try once more; if it stays, the gateway drops `tools` |

**OpenAI's newer models** (GPT-6.1 Sol and others) take tools only over the Responses API. Check that the endpoint serves it, with the same key:

```bash
jq '{model, store: false, input: .messages, tools: [.tools[0].function + {type: "function"}]}' llm-check.json > llm-responses.json
curl -sS --cacert $CA -H @llm-headers -H 'Content-Type: application/json' -d @llm-responses.json \
  -o llm-answer.json -w 'HTTP %{http_code}\n' "$LLM/openai/v1/responses"      # OpenAI style: $LLM/responses
jq '[.output[] | {type, name}]' llm-answer.json                             # one is a function_call
```

A 401, 403 or 404 here means that the people who run the endpoint have to open this address.

### Claude over the Messages API

For the *Anthropic* style, the address is what comes before `/v1/messages`, and the key goes along as `x-api-key`. The same check, with `$LLM`, `$DEPLOYMENT` and
`$CA` of that endpoint and its key in `llm-key`:

```bash
printf 'x-api-key: %s\nanthropic-version: 2023-06-01\n' "$(cat llm-key)" > llm-headers
cat > llm-check.json <<EOT
{"model": "$DEPLOYMENT", "max_tokens": 2000,
 "messages": [{"role": "user", "content": "Use the tool to search the logs for: timeout"}],
 "tools": [{"name": "log_search", "description": "Search the logs", "input_schema": {"type": "object",
   "properties": {"query": {"type": "string"}}, "required": ["query"]}}]}
EOT
curl -sS --cacert $CA -H @llm-headers -H 'Content-Type: application/json' -d @llm-check.json \
  -D llm-answer-headers -o llm-answer.json -w 'HTTP %{http_code} in %{time_total} s\n' "$LLM/v1/messages"
jq '{content: [.content[] | {type, name}], usage}' llm-answer.json            # one is a tool_use
```

A 401 although the key is right: the gateway may want it in another header. LUMINA sends `x-api-key` only (`Authorization: Bearer` for *OpenAI*, `api-key` for *Azure OpenAI*), so that needs a code change (`endpoint_model` in
`backend/lumina/harness/llm.py`), and so does an endpoint that speaks none of the three styles (Bedrock, its own format). Tell the person; don't put a key into
*extra headers*, whose values are shown in LUMINA Admin and in the audit log.

### Tell LUMINA

In the browser: *Models*, *Endpoints*, *Add an endpoint*. With `curl`:

```bash
E=$(jq -n --rawfile key llm-key --arg url "$LLM" --arg v "$VERSION" --arg ca "$CA" '{
    name: "Company LLM proxy", api_style: "azure", base_url: $url, api_version: $v,
    key: ($key | rtrimstr("\n")), cost_field: "cost", cost_header: "", ca_bundle: $ca,
    timeout_seconds: 300}' |
  api -d @- $B/admin/llm-endpoints | jq -r .id)
```

The answer has `has_key: true`, never the key. To change one, send only what changes: `api -X PATCH -d '{"timeout_seconds":600}' $B/admin/llm-endpoints/$E`.

| Field | What to enter |
|-------|---------------|
| `name` | What LUMINA Admins call it. Nobody else sees it |
| `api_style` | `azure`, `openai` or `anthropic` |
| `api_version` | For `azure` only. `""` if the address works without one |
| `base_url` | The part before `/openai/deployments/…` (azure), before `/chat/completions` (openai) or before `/v1/messages` (anthropic). If the model's name is in it, `{deployment}` in its place: one endpoint then serves all models there |
| `cost_field` | Name of the field with the cost of the call, looked for in `usage` and then at the top of the answer. Dots for deeper ones: `billing.total` |
| `cost_header` | If the cost is in a header instead: its name |
| `ca_bundle` | A file the user `lumina` can read. LUMINA doesn't use RHEL's list by itself, so with a company CA enter `/etc/pki/tls/certs/ca-bundle.crt` |
| `timeout_seconds` | How long one answer may take, 5 to 3600. A gateway in between that gives up earlier wins |

**Add the models**, then test each:

```bash
REAL=$(api -d "{\"name\":\"Model A\",\"endpoint_id\":\"$E\",\"deployment\":\"the-deployment-name\",\"context_window\":400000}" \
  $B/admin/models | jq -r .id)
api -X POST $B/admin/models/$REAL/test
```

`name` is what engineers see. `endpoint_id` may be left out while there is only one endpoint. `context_window` is the model's real one in tokens. LUMINA
summarises its context at 250,000 tokens (soft limit) and stops at 275,000 (hard limit); for a
smaller model, also send `soft_limit_tokens` and `hard_limit_tokens` that fit into it, for
example 120000 and 150000 for a window of 200,000.

**Effort level.** How long a model thinks before it answers. Leave it, and LUMINA sends none, so the model's own default applies. To set one, send
`"effort"` with `low`, `medium`, `high`, `xhigh` or `max` (`none` for GPT models only), or choose it in *Models*, where *Test* shows whether the model
has that level ([09](09-analysis-engine.md#effort-level)). Engineers don't see it.

| The test says | Do |
|---------------|----|
| an answer, tokens and a cost | Good |
| `No cost found in the response …` | The model works. Correct `cost_field` or `cost_header` from the raw answer above |
| `The call failed: Connection error.` | CA, port or DNS. LUMINA can't tell which; the raw check above can |
| `It is called over the Responses API.` | Good: this model takes tools only there |
| `… can use tools only over OpenAI's Responses API, and its endpoint doesn't let LUMINA in …` | The endpoint has to serve the address it names |
| `… Error code: 401 …` / `404` | The key / the deployment name or version |
| `[Errno 2] No such file or directory` | The path in `ca_bundle` |

**[not tried]** The first real run. The test above only says "Reply OK" and sends one tool along. Now run a whole
investigation with a real model on the demo ticket, and watch it in the browser:

```bash
mcp start_investigation "{\"project\":\"TRY\",\"ticket\":\"TRY-1\",\"model\":\"Model A\",\"mode\":\"new\",\"wait_seconds\":60}"
```

- **It costs money, and nothing stops it by itself.** LUMINA has no limit on cost or time
  (Siddhu's decision). Watch the *Cost* panel. A good run searches, takes notes and submits a
  report. If it repeats the same call, press **Cancel** in the message box.
- *Fails on the second or later call:* a gateway that handles one tool call but not the
  answers to it. The trace has the failed call with the endpoint's request id.
- *`context_length_exceeded`:* the limits are too high for the model.
- Judge the report as an engineer would. If the agent is confused by LUMINA's prompt or tools,
  that is a finding for the [handover note](#15-hand-over), not something to patch here.

Then make it the default: `api -X PATCH -d "{\"default_model_id\":\"$REAL\"}" $B/admin/projects/<id>`
for each project.

## 10. Jira, RTC and the projects

**First the connections.** Each Jira or RTC server is entered once, with its login. The projects then only choose one. Two
logins on the same server are two connections.

```bash
T=$(jq -n --rawfile s tracker-secret '{name:"Company Jira", tracker_type:"jira",
    base_url:"https://jira.example.com", auth_type:"bearer", username:"", secret:($s|rtrimstr("\n")),
    ca_bundle:"/etc/pki/tls/certs/ca-bundle.crt"}' |
  api -d @- $B/admin/trackers | jq -r .id)
api -X POST $B/admin/trackers/$T/test
```

**Then each project** (key: capitals and digits, 2 to 16; it can't be changed later). `ticket_prefixes` are the ticket keys that
are its own, for Jira; leave it out to allow any:

```bash
api -d "{\"key\":\"ABC\",\"name\":\"Project name\",\"tracker_id\":\"$T\",\"ticket_prefixes\":[\"ABC\"],\"default_model_id\":\"$REAL\"}" \
  $B/admin/projects | jq '{id, key, tracker}'
```

| Tracker | `base_url` | `auth_type` | `username` | secret |
|---------|-----------|-------------|------------|--------|
| Jira Cloud | `https://<company>.atlassian.net` | `basic` | the account's e-mail | API token |
| Jira Data Center | the address people open | `bearer` | empty | personal access token |
| RTC / EWM | usually ends in `/ccm` | `form` (Jazz login), `basic` or `bearer` | the account | its password or token |

**Summaries in tickets** are off. To let people post a report's summary as a comment
([06](06-ticket-sources.md#comments-that-lumina-writes)), the service account needs the right to add comments, and
`LUMINA_PUBLIC_URL` must be the address people open, because the comment links to the report. Ask the person first; then
`api -X PATCH -d '{"post_summaries":true}' $B/admin/trackers/$T` and test the connection again. Post the first one to a ticket that was
made for trying things out. *[not tried]*

**A tag on analysed tickets** is off, too: a project has none until you give it one
([06](06-ticket-sources.md#the-tag-on-analysed-tickets)). Ask the person which tag, and whether LUMINA adds it by itself (`auto_tag`) or people press
*Add tag*. The service account needs the right to edit tickets (Jira: *Edit issues*, and the field *Labels* on the project's edit screen).
With the project's id in `P`: `api -X PATCH -d '{"ticket_tag":"lumina-analysed","auto_tag":false}' $B/admin/projects/$P`, then
`api -X POST $B/admin/projects/$P/ticket-tag/check`. In RTC only the first tag shows whether the account may do it, so begin with
`auto_tag` off, press *Add tag* on a ticket made for trying things out, and **check** in RTC that its other tags are still there. *[not tried]*

**[not tried]** Jira has not been tried against a real server. From a real RTC, tickets were read, but no
attachment downloaded yet. **Check** more than the
test button: fetch a real ticket that has comments and a zip of logs, in the browser under *New
investigation*, and compare it with the tracker: text, comments, attachments and their sizes.

- *Refuses the service account:* wrong token or login type. RTC behind the *Jazz Authorization
  Server* (a redirect to `/jts` or `/oidc`) doesn't take a form login; ask for an application
  password and use `basic`.
- *The test passes but the ticket isn't found:* the account may not see it. Everything the
  account can see becomes visible to all LUMINA users, so it should not have access to
  restricted tickets (F-14).
- *RTC shows empty fields:* its property names differ. Open
  `<base_url>/oslc/workitems/<id>.json` with the account, and put the names into
  `extra: {"properties": {"description": "dcterms:description", …}}` of the connection
  (`PATCH $B/admin/trackers/$T`). The list of names is
  `DEFAULT_PROPERTIES` in `backend/lumina/trackers/rtc.py`.
- *RTC answers 400 for every attachment:* the message shows what RTC itself says. *"You have followed
  a direct link to content hosted in a Jazz server"* means RTC saw no `Referer` header it accepts.
  LUMINA sends one since 0.11.4; if the message still comes, a proxy in between may remove it.
- *The wrong files are ticked:* change the project's file rules in LUMINA Admin, on its tab *Tickets and files*. The
  defaults are a guess (F-16).

## 11. Code graph (optional)

Per project, **[not tried]** with a real graph. In the browser: LUMINA Admin, *Projects*, the project,
its tab *Code graph*, or make someone its Graph Manager on the tab *People* and send them to `/graphs/<KEY>`. Upload the
zip with `graph.json`, enter the date and version of the code, read the checks, make it live.
Only the pinned Graphify build is accepted ([08](08-graphify.md#as-built-phase-5-21-dec-2026)).
Real graphs are confidential: they stay on this server.

**Check:** start a new investigation; its report has a *Code involved* section. An older
investigation keeps the graph it started with.

**Several software versions at the same time** (optional, off at first, since 0.41.0): LUMINA Admin, *New code graphs*, *Let several versions be live*. Then make the graph of each
software version live, and people choose one when they start an investigation ([08](08-graphify.md#several-versions-at-the-same-time)). **[Not tried]** with a real Jira or RTC: fetch a ticket whose version you know and look if the form
chooses it. If not, enter the field under *Jira and RTC*, *Edit*, *Field with the software version*.

### The source code for the agent

Optional, per project, once it has a live code graph. **[Not tried]** with a real graph and its source code. The agent then reads the functions that the log and the graph lead to, and says where the code doesn't
do what it should ([21](21-source-code.md)). It needs a decision by a person, because those lines go to the model at its LLM endpoint, and everyone who opens the investigation sees them.

1. The source code has to be on this server, in the folder that the graph was built from, or one with the same commit.
2. LUMINA Admin, *Projects*, the project, tab *Source code*: choose *The code graph and the source code*, write the folder, **Check the folder**. When LUMINA has no right to read it, the page shows the command (`setfacl`)
   to run as root; it gives the user `lumina` the right to read and nothing else.
3. Untick the folders that the agent must not see, then **Turn on**.

**Check:** the page says *Same code as graph v…*, and a new investigation says *Code graph v… with source code* in its first message. LUMINA's copy takes about 8 MB for each million lines, for each version of the graph.

### New code graphs by themselves

Only when the team that builds the graphs is ready: a job on **this server** then puts each new graph into a
folder, and LUMINA takes it from there ([08](08-graphify.md#new-graphs-by-themselves)). Until it is switched on, nobody
looks into any folder, and graphs are uploaded by hand as above.

1. LUMINA Admin, *New code graphs*, **Switch it on**. This makes a folder per project, such as
   `/srv/lumina/new-graphs/SUZ`.
2. Ask which user the job runs as (for Jenkins often `jenkins`), and give that user the right to write there. As root:

   ```bash
   J=jenkins; D=/srv/lumina/new-graphs
   # the folders of projects that are added later
   setfacl -m u:$J:rx,d:u:$J:rwx,d:u:lumina:rwx $D
   # the folders that are there now
   setfacl -m u:$J:rwx,d:u:$J:rwx,d:u:lumina:rwx $D/*/
   ```

   The user must also be able to pass through the folder above: `/srv/lumina` has the mode 755 from step 5. The other
   folders in it stay closed.
3. Send the team the text from *What to ask the Graphify team* on the same page.

**Check:** as that user, do what the job will do, with a small graph:

```bash
sudo -u jenkins bash -c 'D=/srv/lumina/new-graphs/<KEY>
echo "{ \"commit\": \"4f1c9ab\", \"code_date\": \"2026-12-24\", \"software_version\": \"1.9.0\" }" > "$D/graph-info.json"
install -m 644 graphify-out.zip "$D/graphify-out.zip.part"
mv "$D/graphify-out.zip.part" "$D/graphify-out.zip"'
```

Within about ten minutes, or a minute after *Look now* on `/graphs/<KEY>`, it shows as a new version there. *Can't
take graphs* says which right is missing. **[Not tried]** on RHEL: when the rights are right and LUMINA still can't
read a file, look for SELinux in `ausearch -m avc -ts recent`.

## 12. Python sandbox (optional)

Lets the agent write and run small Python scripts in a container without network. Leave it off
until the rest works; the agent doesn't need it. **[not tried]** with Podman on RHEL.

```bash
stat -fc %T /sys/fs/cgroup          # must be cgroup2fs. RHEL 8: see below
dnf install -y podman
usermod --add-subuids 200000-265535 --add-subgids 200000-265535 lumina
loginctl enable-linger lumina
ID=$(id -u lumina)
echo "Environment=XDG_RUNTIME_DIR=/run/user/$ID" >> /etc/systemd/system/lumina.service.d/local.conf
systemctl daemon-reload && systemctl restart lumina

# the image, built on a machine with internet access: see sandbox/README.md in the release
install -o lumina -m 600 lumina-sandbox-1.tar /srv/lumina/
cd /srv/lumina && sudo -u lumina XDG_RUNTIME_DIR=/run/user/$ID podman load -i lumina-sandbox-1.tar
rm /srv/lumina/lumina-sandbox-1.tar; cd /root/lumina-setup
```

Then in LUMINA Admin, *Python scripts*, *Where scripts run*: engine **Podman**, image `localhost/lumina-sandbox:1`,
**Test the sandbox**.

**Check:** the test says all libraries are there, `network: none`, `inputs: read-only`. If it says
*REACHABLE* or *WRITABLE*, switch the sandbox off again and report it.

- *`cannot find UID/GID` or `newuidmap`:* the `usermod` line, then
  `sudo -u lumina XDG_RUNTIME_DIR=/run/user/$ID podman system migrate`.
- *`requested cgroup controller … is not available`:* cgroups v1, or systemd doesn't pass the
  controllers on to the user. On RHEL 8:
  `grubby --update-kernel=ALL --args="systemd.unified_cgroup_hierarchy=1"` and a reboot, which
  a person must agree to.
- *A file can't be read:* `ausearch -m avc -ts recent`.
- *Fails after a reboot:* `loginctl enable-linger` is missing.

## 13. Let people and their AI assistants in

- **People** open the address and type their name. Nothing to set up.
- **LUMINA Admins:** LUMINA Admin, *People*, *Add a person*, for each of them; two are better than one. LUMINA shows a text
  with a link that works once. With it they choose their own password, so do that together. Later they click *Admin login*. The ID
  `admin`, marked *Shared*, goes in step 15.
- **AI assistants:** in LUMINA Admin, *MCP keys*, one key per person. The page shows the command
  for Claude Code. Each key is shown once; give it to its person, not to a group. Send them the guide
  too: `https://<server>/guide/mcp`, *MCP guide* in the header of the web app. After company sign-in is on (step 16), people
  make their own there.
- **The team's report look** (optional): LUMINA Admin, *Report template*. A person gives you the prepared
  HTML file; upload it, look at the preview, make it live ([19](19-report-template.md)). Without it,
  reports have LUMINA's own layout.
- **Project Admins and Graph Managers** (optional): added on the page *People* too, as many for each project as it needs. The
  link in the text opens their project, and so does *Manage my project* at the top of LUMINA later. The
  Project Admin writes the project's instructions (`AGENTS.md`), skills and scripts at
  `/manage/<KEY>`; you have the same on the project's tab *Skills and instructions*. Good instructions help the agent more than anything else here; see the
  [sample](samples/project-config/AGENTS.md).

**Check:** from a normal computer, one person starts an investigation in the browser, and one
asks their assistant to list the LUMINA projects.

## 14. Backups, and proof that they work

LUMINA backs up the database before each schema change, never by itself at night. Nothing in
LUMINA is deleted automatically either, so a deletion by mistake can only be undone from here.

```bash
cat > /usr/local/sbin/lumina-nightly-backup <<'EOT'
#!/usr/bin/env bash
# Dumps the database, then keeps dated copies of the central folder. Unchanged files are
# hard links to the day before, so a day costs only what is new.
set -euo pipefail
umask 077
TARGET=${1:?usage: lumina-nightly-backup <folder on another disk> [days to keep]}
KEEP=${2:-14}
HOME_DIR=/srv/lumina
test -d "$TARGET"                       # a disk that isn't mounted must be an error
runuser -u lumina -- env LUMINA_HOME=$HOME_DIR /opt/lumina/current/venv/bin/lumina backup
today=$(date +%F)
rsync -aH --delete --exclude=/postgres/ --exclude=/.local/ --exclude=/.config/ \
  --link-dest="$TARGET/latest" "$HOME_DIR/" "$TARGET/$today/"
ln -sfn "$today" "$TARGET/latest"
find "$HOME_DIR/backups" -name 'lumina-db-*-manual-*.sql.gz' -mtime "+$KEEP" -delete
find "$TARGET" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??' | sort | head -n "-$KEEP" |
  xargs -r rm -rf --
EOT
chmod 755 /usr/local/sbin/lumina-nightly-backup

cat > /etc/systemd/system/lumina-backup.service <<'EOT'
[Unit]
Description=Nightly LUMINA backup
After=postgresql.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/lumina-nightly-backup /backup/lumina 14
EOT
cat > /etc/systemd/system/lumina-backup.timer <<'EOT'
[Unit]
Description=Nightly LUMINA backup

[Timer]
OnCalendar=*-*-* 02:00
Persistent=true

[Install]
WantedBy=timers.target
EOT
chmod 644 /etc/systemd/system/lumina-backup.*
systemctl daemon-reload && systemctl enable --now lumina-backup.timer
systemctl start lumina-backup && ls /backup/lumina/latest/backups
```

Replace `/backup/lumina` with the folder the person named; it must exist, and only root should be able to
open it. The first run says that `latest` doesn't exist yet; that is fine. **The copy contains
`config/secret.key`, `lumina.env` and all logs, so protect it like the server.** Without
`secret.key`, the LLM key and tracker secrets in the database can't be read and must be entered
again. An investigation that runs during the backup may be copied half way; finished ones are
complete.

**Restore test.** Do it now, while nothing real is in LUMINA. It replaces the database:

```bash
DUMP=$(ls -t /srv/lumina/backups/lumina-db-*.sql.gz | head -1); echo "$DUMP"
systemctl stop lumina
sudo -u postgres dropdb lumina
sudo -u postgres createdb --owner lumina --template template0 --encoding UTF8 lumina
gunzip -c "$DUMP" | sudo -u lumina psql -q -o /dev/null lumina
systemctl start lumina; sleep 15; mcp list_projects '{}'
```

**Check:** the projects are there, the demo report opens, and the LLM test of step 9 still works,
which shows that `secret.key` fits. *`Peer authentication failed`:* the local rule in
`pg_hba.conf` is not `peer`; use `PGPASSWORD=$(cat db-password) psql -h localhost -U lumina -q lumina`.

## 15. Hand over

1. **Restart test.** With the person's agreement, reboot. LUMINA, PostgreSQL and nginx must come
   back by themselves: `curl -sS https://lumina.example.com/api/v1/health`.
2. **Remove the setup check:** in LUMINA Admin, delete its investigations under *Storage*,
   the project `TRY`, the connection *Demo tickets* and the demo model, or keep the demo model switched off. Revoke the key:
   `api -X POST $B/admin/mcp-keys/$MCP_KEY_ID/revoke`.
3. **Hand over LUMINA Admin.** The person logs in with their own ID (step 13) and removes the ID `admin` on the page
   *People*. That also ends your own sign-in. Until that is done, whoever knows its password can change everything.
4. **Delete the secrets of the setup:** after the person confirms they have what they need,
   `cd / && rm -rf /root/lumina-setup`. The database password stays in `lumina.env`.
5. **Write the handover note** to `/srv/lumina/config/SETUP-NOTES.md` (owner `lumina`, mode 640).
   No secrets in it. It has:
   - date, release, RHEL version, server size, and the paths and ports you changed;
   - the answers to SV-1 to SV-9 for this server;
   - which certificate and when it **expires**, and where backups go;
   - each **[not tried]** part: tried or not, and what happened, with the exact message;
   - what you decided yourself, and what is still missing from *What only a person can give*.
6. **Tell the developer (Siddhu)** what didn't work or was wrong in this guide. Findings without
   company details can go into the repository.

| Done when | How to see it |
|-----------|---------------|
| The page opens over HTTPS from a normal computer | browser |
| An investigation with a **real** model on a **real** ticket has a report | the report page |
| The test of each model shows tokens and cost | *Models*, *Edit*, *Test* |
| Last night's backup exists on the other disk, and one was restored | `ls <backup folder>/latest/backups` |
| It survives a reboot | health address |
| No secret is left in `/root/lumina-setup`, `lumina.env` has no admin password | `ls`, `grep -c ADMIN_PASSWORD` |

## 16. Company sign-in (optional)

People then sign in with their company account instead of typing a name. **Only when Siddhu or the person asks for it**;
LUMINA works without. It needs HTTPS (step 7), and what it does is in
[13](13-security-and-operations.md#company-sign-in-sso). **[not tried]** with a company's own service.

1. **Ask the IT team** to register LUMINA in the company's sign-in service, as a web application with a server:

   | They need | Value |
   |-----------|-------|
   | Kind | OpenID Connect, authorization code flow with PKCE, confidential client |
   | Redirect address | `https://lumina.example.com/api/v1/auth/callback` |
   | Address after signing out | `https://lumina.example.com/signed-out` |
   | Scopes | `openid profile email` |
   | Who may use it | everyone who may read all investigations: whoever they let in can, until [project access](#project-access-some-days-later) is on |

   They give back the **issuer** (an address), the **client ID**, and a **client secret** with its end date. If their rules
   forbid secrets, make a key and a certificate on the server and give them only the certificate.
2. **The server must reach the issuer.** This shows its settings:
   `curl -sS <issuer>/.well-known/openid-configuration | head -c 300`. If only a CA of the company makes it work
   (`--cacert`), its path goes into *Company CA bundle* under *More
   settings* in step 3. A web proxy: see step 6.
3. **LUMINA Admin, *Company sign-in*:** open LUMINA at its real address, enter the values, save. The page shows the redirect
   address again, to compare with what IT registered. Enter the secret there and nowhere else.
4. **Set *Test*, then *Try the sign-in*.** A person has to sign in with their own account. The page then shows the name that
   LUMINA was told. Is it a login name instead of a full name? Choose another field under *More settings*; the page lists
   the fields that came. Nothing has changed for anyone else yet.
5. **Choose the LUMINA Admins.** *On* needs one with a company account: press *Make … a LUMINA Admin* under the try. Do steps 4 and 5 with
   everyone who will be LUMINA Admin; two are better than one. They are all on the page *People*. One of them keeps an ID
   and a password too, for the day the company sign-in is down.
6. **Tell people, then set *On*.** Whoever is working is asked to sign in and keeps what they typed.
7. **In the days after,** on the page *People*: people are listed once they have signed in. *Roles from before company sign-in* on top has the Project Admins and Graph
   Managers, whose IDs open nothing any more: compare the name and give the role to the company account with one click. Under *Names that were typed*, say whose each
   name is; do it within 90 days for names with an MCP key, or those people make themselves a new one.
8. **AI assistants for everyone:** nothing to do. Everyone who signed in can make a key on the page *MCP guide*; tell them. If only LUMINA Admins should make keys, choose that in LUMINA Admin, *MCP keys*, right after setting *On*;
   the setting shows only then.

**Check:** a private browser window goes to the company's sign-in page and comes back with the person's full name on top.
A LUMINA Admin opens `/admin` without an ID. On the page *MCP guide*, *Make my key* and the command below it connect Claude Code, and the page says *It works*.
`curl -sS https://lumina.example.com/api/v1/projects` answers *Sign in with your company account first*. An assistant with an MCP
key still works.

- *The service says the redirect address is wrong:* it must be the same letter by letter, with `https` and without a slash
  at the end.
- *The try fails:* the page says why. *"calls itself …":* enter that as the issuer.
- *Nobody can get in:* `sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina sign-in off`, at once and
  without a restart.
- *Nobody is LUMINA Admin any more:* open `/login`, log in with the ID of a LUMINA Admin, then *People*.
- **Write down** in the handover note who to ask at IT, and when the secret or certificate **expires**.

### Project access, some days later

With company sign-in alone, everyone who signs in opens every project. *Project access* is a second switch: people open only the projects they were given access to, and ask for others
([07](07-lumina-admin.md#project-access)). **Only when Siddhu or the person asks for it.** Give people some days with company sign-in first, because LUMINA knows only who signed in once.

1. **LUMINA Admin, *Company sign-in*, *Who lets people in*:** every project should have a Project Admin with a company account. *Only LUMINA Admins* means that you answer its requests. *Choose a Project Admin* leads to the right page.
2. **Let people in who need it on the first day** (optional): on a project's tab *People*, or on *People* in LUMINA Admin with the role *User*. Whoever has no role asks once.
3. **MCP keys:** on *People*, say whose the typed names with a key are. Keys without a person open nothing from the switch on. The others open their person's projects, and a yes counts for them at once.
4. **Tell people and the Project Admins,** then set *Project access* to *On*. LUMINA says before how many people have no project yet. It sends no mails: Project Admins find *Access requests* with a number in the menu of LUMINA.

**Check:** someone without a role sees the page where they choose projects, and a link to a report says whose project it is. After a Project Admin says yes, both open by themselves.

- *Too much went wrong at once:* set it to *Off* on the same page. Everyone opens everything again at once, and the access that was given stays for the next time.

## Looking after it

| When | What |
|------|------|
| Daily | *Health* in LUMINA Admin: what doesn't work, what needs a look, what failed ([07](07-lumina-admin.md#health)). LUMINA sends no mail about it |
| In the company's monitoring | `GET /api/v1/health` is `ok`; `systemctl is-failed lumina lumina-backup postgresql nginx`; free space on `/srv` (`df -h`) |
| Weekly | `grep -c ' ERROR ' /srv/lumina/logs/lumina.log`, and read the new ones |
| When the disk fills | *Storage* in LUMINA Admin deletes old investigations and unused downloads ([13](13-security-and-operations.md#freeing-the-disk)). Don't delete files under `data/` by hand |
| New release | [INSTALL.md](../deploy/release/INSTALL.md), *Upgrade*. Tell people first: running investigations continue after the restart, but wait for it |
| A certificate, key or token changes | nginx files; LUMINA Admin for the LLM key, tracker secrets and the secret of company sign-in. No restart for those |

## What has never been tried

| Part | What was done instead | Watch for |
|------|-----------------------|-----------|
| RHEL itself: packages, SELinux, firewall, the systemd units | The same steps on another Linux, without SELinux and systemd | `ausearch -m avc`, paths |
| A real model through the company's proxy (F-26) | A made-up proxy in both API styles, and a scripted model | tool calls over many turns, cost field, long answers cut by a gateway, how good the reports are |
| Real Jira (S1) | Made-up servers in the tests | login type, big attachments |
| Posting a summary to a real Jira or RTC | Made-up servers | the right to add comments; in RTC, bold text and links in the comment |
| Attachments from a real RTC (S2). Reading its tickets has worked | Made-up servers in the tests | a 400 for each attachment, big attachments |
| A real code graph (S3) | Graphify output for made-up code | size, time, warnings of the checks |
| The source code for the agent | A made-up project; the source of Linux for size and time; the command for the rights on Ubuntu | *Same code as the graph* on the tab *Source code*; which functions the agent reads, and if its gaps are real |
| New code graphs by themselves, with the team's job | A second user on the same machine and a small script | step 11, rights of the job's user |
| Podman without root on RHEL (SV-2, SV-7) | Docker | step 12 |
| Project access with the company's own people | A made-up sign-in service, 60 made-up people, 35 projects | whether the Project Admins see the requests in time without a mail |
| Company sign-in with the company's own service | Keycloak 26.6 on the same machine, with a secret and with a certificate | which field has the full name, the company CA, whether IT allows a client secret |
| Claude Code on the company network | The official MCP Python client, and connecting Claude Code to a LUMINA on the same computer | the company CA and the web proxy in the assistant's own settings; the MCP guide, *When it doesn't work* |
| 30 to 40 people at once, 5 GB of logs | Small logs | Reading logs into the index runs at 1.5 to 4 MB/s, so **5 GB can take an hour**. The start screen shows how far it is, and *Cancel* works in the middle; both were tried with 240 MB |

## If you are stuck

1. Read the message, then the log: `tail -n 100 /srv/lumina/logs/lumina.log`. The id in an error
   message, or an investigation's id, finds the lines that belong to it.
2. Find which side it is on, from the outside in: health on `127.0.0.1:8000`, then through nginx,
   then the LLM endpoint or tracker with plain `curl`.
3. Look at what changed last. Undo that one thing before trying the next.
4. Tell the person: the step, the exact message, what you tried, and what you need. Don't work
   around a check.
