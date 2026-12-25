import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ROLE_LABELS,
  adminApi,
  peopleApi,
  trackersApi,
  type AdminProject,
  type FileRules,
  type FileRulesState,
  type ProjectRoleName,
} from "../../api";
import { RoleOptions } from "../../components/AddPerson";
import { PersonSelect } from "../../components/PersonSelect";
import { TrackerSelect, trackerChange, trackerValue } from "../../components/TrackerSelect";
import { useAsync } from "../../useAsync";

function lines(text: string) {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

/** Which Jira or RTC connection the project uses, and which tickets there are its own. */
function TicketsCard({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const trackers = useAsync(trackersApi.list);
  const [value, setValue] = useState(trackerValue(project));
  const [prefixes, setPrefixes] = useState(project.ticket_prefixes.join(", "));
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const chosen = trackers.data?.find((t) => t.id === value);
  const jira = (chosen?.tracker_type ?? value) === "jira";

  async function run(action: () => Promise<{ ok: boolean; text: string }>) {
    setBusy(true);
    setMsg(null);
    try {
      setMsg(await action());
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    run(async () => {
      await adminApi.updateProject(project.id, {
        ...trackerChange(value),
        ticket_prefixes: prefixes.split(/[,\s]+/).filter(Boolean),
      });
      onSaved();
      return { ok: true, text: "Saved." };
    });
  const test = (id: string) =>
    run(async () => {
      const r = await trackersApi.test(id);
      return { ok: r.ok, text: r.message };
    });

  return (
    <form
      className="card setup-card"
      aria-labelledby="trk-h"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div>
        <h2 id="trk-h">Tickets</h2>
        <p className="muted" style={{ margin: "2px 0 0", fontSize: 13.5 }}>
          Where this project's tickets come from. The address and the login are kept once for all
          projects, on the page <Link to="/admin/trackers">Jira and RTC</Link>.
        </p>
      </div>
      <div className="setup-scroll">
        <label className="field">
          Connection
          <TrackerSelect trackers={trackers.data ?? []} value={value} onChange={setValue} />
          {chosen && (
            <span className="hint trk-at">
              {chosen.mode === "demo" ? "Made-up tickets, no server" : chosen.base_url}
              {chosen.mode === "live" && chosen.username && `, as ${chosen.username}`}
            </span>
          )}
        </label>
        {jira && (
          <label className="field">
            Ticket keys
            <input
              value={prefixes}
              onChange={(e) => setPrefixes(e.target.value.toUpperCase())}
              placeholder="e.g. SUZ, TCU"
            />
            <span className="hint">
              Only tickets that start with one of these can be fetched here. Empty: any ticket.
            </span>
          </label>
        )}
      </div>
      {(msg || trackers.error) && (
        <div className={msg?.ok ? "tag ok" : "error"} role="status" style={{ whiteSpace: "normal" }}>
          {msg?.text ?? trackers.error}
        </div>
      )}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={() => chosen && test(chosen.id)} disabled={busy || !chosen}>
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

/** The project's two pages of its own: its code graph, and its agent setup. */
function OwnPages({ project }: { project: AdminProject }) {
  return (
    <div className="gcards">
      <section className="card gcard" aria-labelledby="graph-h">
        <h2 id="graph-h">Code graph</h2>
        <p className="muted">
          {project.graph ? <>Live: {project.graph.label}. </> : "No graph is live yet. "}
          <Link to={`/graphs/${project.key}`}>Open the code graph page</Link>
        </p>
      </section>
      <section className="card gcard" aria-labelledby="setup-h">
        <h2 id="setup-h">Agent setup</h2>
        <p className="muted">
          This project's instructions, skills, sub-agents, scripts and docs, on top of the global
          setup. <Link to={`/manage/${project.key}`}>Open the agent setup page</Link>
        </p>
      </section>
    </div>
  );
}

/** Who has a role in this project: several people can have the same one (F-40). */
function RolesCard({ project }: { project: AdminProject }) {
  const people = useAsync(() => peopleApi.list({ limit: 1000 }));
  const [personId, setPersonId] = useState("");
  const [role, setRole] = useState<ProjectRoleName>("graph_manager");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // While company sign-in is on, roles count for company accounts, else for IDs with a password.
  const on = people.data?.sign_in_on ?? false;
  const all = (people.data?.people ?? []).filter((p) => (on ? p.company : p.login));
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
        <div className="roles-list">
          {here.map(({ p, r }) => (
            <div className="ppl-line" key={p.id}>
              <span className="ppl-what">
                {p.name}
                <span className="muted">, {ROLE_LABELS[r.role]}</span>{" "}
                {p.blocked_at && <span className="tag fail">Blocked</span>}
                {p.login?.shared && <span className="tag warn">Shared</span>}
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
            <RoleOptions />
          </select>
        </label>
        <button type="submit" className="btn pri" disabled={busy || !personId}>
          Give the role
        </button>
        <p className="muted">
          {on ? (
            <>
              People are listed after they signed in once. More on the page <Link to="/admin/people">People</Link>.
            </>
          ) : (
            <>
              Not in the list? <Link to={`/admin/people?add=1&project=${project.id}`}>Add a person</Link> with an ID
              and a password.
            </>
          )}
        </p>
      </form>
      {(error || people.error) && <div className="error">{error || people.error}</div>}
    </section>
  );
}

/** Where a project's tickets come from, and its file rules (LUMINA Admin). */
export function AdminProjectSetup() {
  const { id = "" } = useParams();
  const project = useAsync(() => adminApi.project(id), [id]);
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
            Where this project's tickets come from, which of their files go to the agent, and who
            manages its code graph and its agent setup.
          </p>
        </div>
      </div>
      {(project.error || rules.error) && <div className="error">{project.error || rules.error}</div>}
      {project.data && (
        <>
          <OwnPages project={project.data} />
          <RolesCard project={project.data} />
        </>
      )}
      <div className="setup-grid">
        {project.data && <TicketsCard project={project.data} onSaved={project.reload} />}
        {(rulesState ?? rules.data) && (
          <RulesCard projectId={id} rules={(rulesState ?? rules.data)!} onSaved={setRulesState} />
        )}
      </div>
    </>
  );
}
