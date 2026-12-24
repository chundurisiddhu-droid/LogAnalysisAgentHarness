import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ROLE_LABELS,
  TRACKER_LABELS,
  adminApi,
  graphApi,
  peopleApi,
  setupApi,
  type AdminProject,
  type FileRules,
  type FileRulesState,
  type ProjectRoleName,
  type TrackerConnection,
} from "../../api";
import { PersonSelect } from "../../components/PersonSelect";
import { useCompany } from "../../identity";
import { useAsync } from "../../useAsync";

const AUTH_LABELS: Record<string, string> = {
  basic: "User name + API token or password",
  bearer: "Personal access token (Bearer)",
  form: "Jazz form login (j_security_check)",
};

function lines(text: string) {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

function TrackerCard({ projectId, conn, onSaved }: { projectId: string; conn: TrackerConnection; onSaved: () => void }) {
  const [mode, setMode] = useState(conn.mode);
  const [baseUrl, setBaseUrl] = useState(conn.base_url);
  const [authType, setAuthType] = useState(conn.auth_type);
  const [username, setUsername] = useState(conn.username);
  const [secret, setSecret] = useState("");
  const [clearSecret, setClearSecret] = useState(false);
  const [apiVersion, setApiVersion] = useState(conn.api_version);
  const [prefixes, setPrefixes] = useState(conn.ticket_prefixes.join(", "));
  const [verifyTls, setVerifyTls] = useState(conn.verify_tls);
  const [caBundle, setCaBundle] = useState(conn.ca_bundle);
  const [timeout, setTimeoutS] = useState(conn.timeout_seconds);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const jira = conn.tracker_type === "jira";

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await adminApi.saveTracker(projectId, {
        mode,
        base_url: baseUrl,
        auth_type: authType,
        username,
        secret: secret || null,
        clear_secret: clearSecret,
        api_version: apiVersion,
        ticket_prefixes: prefixes.split(/[,\s]+/).filter(Boolean),
        verify_tls: verifyTls,
        ca_bundle: caBundle,
        timeout_seconds: timeout,
      });
      setSecret("");
      setClearSecret(false);
      setMsg({ ok: true, text: "Saved." });
      onSaved();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await adminApi.testTracker(projectId);
      setMsg({ ok: r.ok, text: r.message });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card setup-card" onSubmit={save} aria-labelledby="trk-h">
      <div>
        <h2 id="trk-h">Tracker connection</h2>
        <p className="muted" style={{ margin: "2px 0 0", fontSize: 13.5 }}>
          {TRACKER_LABELS[conn.tracker_type]} · one service account for this project (T-5).
          {conn.updated_by && ` Last changed by ${conn.updated_by}.`}
        </p>
      </div>
      <div className="setup-scroll">
        <div className="field">
          Mode
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <label className={`choice${mode === "live" ? " on" : ""}`}>
              <input type="radio" name="mode" checked={mode === "live"} onChange={() => setMode("live")} />
              <span>
                Live
                <small>The company's {TRACKER_LABELS[conn.tracker_type]} server</small>
              </span>
            </label>
            <label className={`choice${mode === "demo" ? " on" : ""}`}>
              <input type="radio" name="mode" checked={mode === "demo"} onChange={() => setMode("demo")} />
              <span>
                Demo
                <small>Made-up tickets with generated logs, to try LUMINA</small>
              </span>
            </label>
          </div>
        </div>
        {mode === "live" && (
          <>
            <label className="field">
              Address
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder={jira ? "https://your-site.atlassian.net" : "https://rtc.example.com/ccm"}
              />
              <span className="hint">
                {jira ? "The Jira site address." : "The EWM/RTC address, usually ending in /ccm."}
              </span>
            </label>
            <div className="row">
              <label className="field">
                Login
                <select value={authType} onChange={(e) => setAuthType(e.target.value)}>
                  {conn.auth_types.map((a) => (
                    <option key={a} value={a}>
                      {AUTH_LABELS[a] ?? a}
                    </option>
                  ))}
                </select>
              </label>
              {jira && (
                <label className="field">
                  REST API version
                  <select value={apiVersion} onChange={(e) => setApiVersion(e.target.value)}>
                    <option value="3">3 (Jira Cloud)</option>
                    <option value="2">2 (Data Center)</option>
                  </select>
                </label>
              )}
            </div>
            {authType !== "bearer" && (
              <label className="field">
                Service account {jira ? "e-mail" : "user name"}
                <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
              </label>
            )}
            <label className="field">
              {authType === "bearer" ? "Token" : jira ? "API token" : "Password"}
              <input
                type="password"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                placeholder={conn.has_secret ? "Stored. Type a new one to replace it." : "Not set"}
                autoComplete="new-password"
              />
              <span className="hint">
                Stored encrypted with the key in the central folder (config/secret.key). Never shown
                again.
              </span>
            </label>
            {conn.has_secret && (
              <label className="toggle">
                <input type="checkbox" checked={clearSecret} onChange={(e) => setClearSecret(e.target.checked)} />
                Remove the stored secret
              </label>
            )}
            <div className="row">
              <label className="field">
                Ticket keys {jira ? "(prefixes)" : ""}
                <input
                  value={prefixes}
                  onChange={(e) => setPrefixes(e.target.value.toUpperCase())}
                  placeholder={jira ? "e.g. SUZ, TCU (empty = any)" : "not used for RTC"}
                  disabled={!jira}
                />
              </label>
              <label className="field">
                Timeout (seconds)
                <input
                  type="number"
                  min={5}
                  max={600}
                  value={timeout}
                  onChange={(e) => setTimeoutS(Number(e.target.value))}
                />
              </label>
            </div>
            <label className="field">
              Company CA bundle <span className="hint">optional: path on the server</span>
              <input value={caBundle} onChange={(e) => setCaBundle(e.target.value)} placeholder="/etc/pki/tls/certs/company-ca.pem" />
            </label>
            <label className="toggle">
              <input type="checkbox" checked={verifyTls} onChange={(e) => setVerifyTls(e.target.checked)} />
              Check the server's certificate (keep this on)
            </label>
          </>
        )}
      </div>
      {msg && (
        <div className={msg.ok ? "tag ok" : "error"} role="status" style={{ whiteSpace: "normal" }}>
          {msg.text}
        </div>
      )}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={test} disabled={busy || !conn.configured}>
          Test connection
        </button>
        <button type="submit" className="btn pri" disabled={busy}>
          Save
        </button>
      </div>
    </form>
  );
}

function RulesCard({ projectId, rules, onSaved }: { projectId: string; rules: FileRulesState; onSaved: (r: FileRulesState) => void }) {
  const [include, setInclude] = useState(rules.include.join("\n"));
  const [exclude, setExclude] = useState(rules.exclude.join("\n"));
  const [patterns, setPatterns] = useState(rules.log_patterns.join("\n"));
  const [peek, setPeek] = useState(rules.peek);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    setInclude(rules.include.join("\n"));
    setExclude(rules.exclude.join("\n"));
    setPatterns(rules.log_patterns.join("\n"));
    setPeek(rules.peek);
  }, [rules]);

  async function run(action: () => Promise<FileRulesState>, ok: string) {
    setMsg(null);
    try {
      onSaved(await action());
      setMsg({ ok: true, text: ok });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  const body: FileRules = { include: lines(include), exclude: lines(exclude), log_patterns: lines(patterns), peek };
  return (
    <form
      className="card setup-card"
      aria-labelledby="rules-h"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => adminApi.saveFileRules(projectId, body), "Saved. New file lists use these rules.");
      }}
    >
      <div>
        <h2 id="rules-h">
          File rules {rules.is_default && <span className="tag old">LUMINA defaults</span>}
        </h2>
        <p className="muted" style={{ margin: "2px 0 0", fontSize: 13.5 }}>
          Which files in tickets and archives are ticked for the agent. One rule per line:{" "}
          <code>*.log</code> matches names, <code>FS/</code> a folder anywhere, <code>logs/**/*.txt</code> a path.
          The defaults are a first guess for Android logcat zips (F-16 still open).
        </p>
      </div>
      <div className="setup-scroll rules">
        <label className="field">
          Tick (include)
          <textarea className="mono" rows={17} value={include} onChange={(e) => setInclude(e.target.value)} />
        </label>
        <label className="field">
          Never tick (wins over Tick)
          <textarea className="mono" rows={17} value={exclude} onChange={(e) => setExclude(e.target.value)} />
        </label>
        <label className="field" style={{ gridColumn: "1 / -1" }}>
          Extra log line patterns <span className="hint">regular expressions for your own log formats</span>
          <textarea
            className="mono"
            rows={3}
            value={patterns}
            onChange={(e) => setPatterns(e.target.value)}
            placeholder={"^#\\d+ \\[\\w+\\]"}
          />
        </label>
        <label className="toggle" style={{ gridColumn: "1 / -1" }}>
          <input type="checkbox" checked={peek} onChange={(e) => setPeek(e.target.checked)} />
          Also tick files whose first lines look like log lines ("Looks like a log")
        </label>
      </div>
      {msg && (
        <div className={msg.ok ? "tag ok" : "error"} role="status" style={{ whiteSpace: "normal" }}>
          {msg.text}
        </div>
      )}
      <div className="dlg-actions">
        <button
          type="button"
          className="btn"
          disabled={rules.is_default}
          onClick={() => run(() => adminApi.resetFileRules(projectId), "Back to LUMINA's defaults.")}
        >
          Reset to defaults
        </button>
        <button type="submit" className="btn pri">
          Save rules
        </button>
      </div>
    </form>
  );
}

/** The project's live code graph, a link to its graph page, and the Graph Manager password. */
function GraphCard({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const byName = Boolean(useCompany()); // the project's passwords open nothing then
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(value: string | null, ok: string) {
    setBusy(true);
    setMsg(null);
    try {
      await graphApi.setPassword(project.id, value);
      setPassword("");
      setMsg({ ok: true, text: ok });
      onSaved();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card gcard" aria-labelledby="graph-h">
      <div>
        <h2 id="graph-h">Code graph</h2>
        <p className="muted">
          {project.graph ? <>Live: {project.graph.label}. </> : "No graph is live yet. "}
          <Link to={`/graphs/${project.key}`}>Open the code graph page</Link>
        </p>
        {!byName && (
          <p className="muted">
            {project.graph_password_set
              ? "The Graph Manager signs in there with the password you set."
              : "No Graph Manager password: only you can upload and manage graphs."}
          </p>
        )}
      </div>
      {!byName && (
        <form
          className="gcard-r"
          onSubmit={(e) => {
            e.preventDefault();
            save(
              password,
              project.graph_password_set
                ? "Changed. Earlier Graph Manager sign-ins have ended."
                : "Set. Give it to the project's Graph Manager.",
            );
          }}
        >
          <label className="field">
            Graph Manager password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={
                project.graph_password_set
                  ? "Set. Type a new one to change it"
                  : "Not set (at least 10 characters)"
              }
              autoComplete="new-password"
            />
          </label>
          <button type="submit" className="btn pri" disabled={busy || password.length < 10}>
            {project.graph_password_set ? "Change" : "Set password"}
          </button>
          {project.graph_password_set && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => save(null, "Turned off. Only you can upload graphs for this project now.")}
            >
              Turn off
            </button>
          )}
        </form>
      )}
      {msg && (
        <div className={`gcard-msg ${msg.ok ? "ok" : "error"}`} role="status">
          {msg.text}
        </div>
      )}
    </section>
  );
}

/** The project's agent setup: a link to its page, and the Project Admin password. */
function AgentSetupCard({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const byName = Boolean(useCompany()); // the project's passwords open nothing then
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(value: string | null, ok: string) {
    setBusy(true);
    setMsg(null);
    try {
      await setupApi.setPassword(project.id, value);
      setPassword("");
      setMsg({ ok: true, text: ok });
      onSaved();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card gcard" aria-labelledby="setup-h">
      <div>
        <h2 id="setup-h">Agent setup</h2>
        <p className="muted">
          This project's instructions, skills, sub-agents, scripts and docs, on top of the global
          setup. <Link to={`/manage/${project.key}`}>Open the agent setup page</Link>
        </p>
        {!byName && (
          <p className="muted">
            {project.admin_password_set
              ? "The Project Admin signs in there with the password you set; it opens the code graph page too."
              : "No Project Admin password: only you can change this project's agent setup."}
          </p>
        )}
      </div>
      {!byName && (
        <form
          className="gcard-r"
          onSubmit={(e) => {
            e.preventDefault();
            save(
              password,
              project.admin_password_set
                ? "Changed. Earlier Project Admin sign-ins have ended."
                : "Set. Give it to the project's Project Admin.",
            );
          }}
        >
          <label className="field">
            Project Admin password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={
                project.admin_password_set
                  ? "Set. Type a new one to change it"
                  : "Not set (at least 10 characters)"
              }
              autoComplete="new-password"
            />
          </label>
          <button type="submit" className="btn pri" disabled={busy || password.length < 10}>
            {project.admin_password_set ? "Change" : "Set password"}
          </button>
          {project.admin_password_set && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => save(null, "Turned off. Only you can change this project's agent setup now.")}
            >
              Turn off
            </button>
          )}
        </form>
      )}
      {msg && (
        <div className={`gcard-msg ${msg.ok ? "ok" : "error"}`} role="status">
          {msg.text}
        </div>
      )}
    </section>
  );
}

/** With company sign-in on: who has a role in this project, instead of its two passwords. */
function RolesCard({ project }: { project: AdminProject }) {
  const people = useAsync(() => peopleApi.list({ limit: 1000 }));
  const [personId, setPersonId] = useState("");
  const [role, setRole] = useState<ProjectRoleName>("graph_manager");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const all = people.data?.people ?? [];
  const here = all.flatMap((p) => p.roles.filter((r) => r.project_id === project.id).map((r) => ({ p, r })));

  async function set(id: string, to: ProjectRoleName | null) {
    setBusy(true);
    setError(null);
    try {
      await peopleApi.setRole(id, project.id, to);
      setPersonId("");
      people.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card roles" aria-labelledby="roles-h">
      <div>
        <h2 id="roles-h">Who looks after it</h2>
        <p className="muted">
          A Graph Manager looks after the code graph. A Project Admin does that too, and changes the agent
          setup. A LUMINA Admin can do both in every project.
        </p>
        {people.data && here.length === 0 && <p>Nobody has a role in this project yet.</p>}
        {here.map(({ p, r }) => (
          <div className="ppl-line" key={p.id}>
            <span className="ppl-what">
              {p.name} {p.blocked_at && <span className="tag fail">Blocked</span>}
              <span className="muted"> {ROLE_LABELS[r.role]}</span>
            </span>
            <button
              className="lk"
              disabled={busy}
              aria-label={`Take the role of ${p.name} away`}
              onClick={() => void set(p.id, null)}
            >
              Take away
            </button>
          </div>
        ))}
      </div>
      <form
        className="roles-add"
        onSubmit={(e) => {
          e.preventDefault();
          void set(personId, role);
        }}
      >
        <label className="field">
          Person
          <PersonSelect
            people={all.filter((p) => !here.some((h) => h.p.id === p.id))}
            value={personId}
            onChange={setPersonId}
          />
        </label>
        <label className="field">
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as ProjectRoleName)}>
            <option value="graph_manager">{ROLE_LABELS.graph_manager}</option>
            <option value="project_admin">{ROLE_LABELS.project_admin}</option>
          </select>
        </label>
        <button type="submit" className="btn pri" disabled={busy || !personId}>
          Give the role
        </button>
        <p className="muted">
          People are listed after they signed in once. More on the page <Link to="/admin/people">People</Link>.
        </p>
      </form>
      {(error || people.error) && <div className="error">{error || people.error}</div>}
    </section>
  );
}

/** A project's tracker connection and file rules (LUMINA Admin). */
export function AdminProjectSetup() {
  const { id = "" } = useParams();
  const byName = Boolean(useCompany());
  const project = useAsync(() => adminApi.project(id), [id]);
  const tracker = useAsync(() => adminApi.tracker(id), [id]);
  const rules = useAsync(() => adminApi.fileRules(id), [id]);
  const [rulesState, setRulesState] = useState<FileRulesState | null>(null);

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>
            <Link to="/admin">Projects</Link> / {project.data?.name ?? "…"}
          </h1>
          <p>
            Where LUMINA fetches this project's tickets, which of their files go to the agent, and
            who manages its code graph and its agent setup.
          </p>
        </div>
      </div>
      {(project.error || tracker.error || rules.error) && (
        <div className="error">{project.error || tracker.error || rules.error}</div>
      )}
      {project.data && (
        <div className="gcards">
          <GraphCard project={project.data} onSaved={project.reload} />
          <AgentSetupCard project={project.data} onSaved={project.reload} />
        </div>
      )}
      {project.data && byName && <RolesCard project={project.data} />}
      <div className="setup-grid">
        {tracker.data && <TrackerCard projectId={id} conn={tracker.data} onSaved={tracker.reload} />}
        {(rulesState ?? rules.data) && (
          <RulesCard projectId={id} rules={(rulesState ?? rules.data)!} onSaved={setRulesState} />
        )}
      </div>
    </>
  );
}
