import { Link } from "react-router-dom";
import { AGENT_LABELS, TRACKER_LABELS, type Project } from "../api";
import { useShell } from "../components/AppShell";

export function ProjectTile({ p }: { p: Project }) {
  return (
    <Link to={`/projects/${p.key}`} className="tile" style={{ color: "inherit", textDecoration: "none" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <b>{p.name}</b>
        {p.status === "locked" ? (
          <span className="chip old">Locked</span>
        ) : (
          <span className="chip ok">Active</span>
        )}
      </div>
      <span className="sub mono">
        {p.key} · {TRACKER_LABELS[p.tracker_type]}
      </span>
      <span className="sub">
        Default agent <span className="tag-ag">{AGENT_LABELS[p.default_agent]}</span>
        {p.default_model && <> · {p.default_model.name}</>}
      </span>
      <span className="sub">No investigations yet</span>
    </Link>
  );
}

export function Dashboard() {
  const { projects } = useShell();
  const list = projects.data ?? [];

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>
            Every investigation in all {list.length} {list.length === 1 ? "project" : "projects"}.
            Open any of them, read its report or continue it in the chat.
          </p>
        </div>
        <button className="btn-red" disabled title="Comes with ticket intake (phase 2)">
          + New investigation
        </button>
      </div>

      {projects.error && <div className="notice">Couldn't load projects: {projects.error}</div>}

      <section aria-labelledby="proj-h" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h2 id="proj-h">Projects</h2>
        {list.length ? (
          <div className="grid4">
            {list.map((p) => (
              <ProjectTile key={p.id} p={p} />
            ))}
          </div>
        ) : (
          !projects.loading && (
            <div className="empty">
              No projects yet. A LUMINA Admin adds them in <Link to="/admin">LUMINA Admin</Link>.
            </div>
          )
        )}
      </section>

      <section aria-labelledby="inv-h" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h2 id="inv-h">Investigations</h2>
        <div className="empty">
          No investigations yet. Starting one from a Jira or RTC ticket comes in the next phase.
        </div>
      </section>
    </main>
  );
}
