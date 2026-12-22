import { Link } from "react-router-dom";
import { AGENT_LABELS, api, TRACKER_LABELS, type Project, type ProjectStats } from "../api";
import { useShell } from "../components/AppShell";
import { InvestigationSearch } from "../components/InvestigationSearch";
import { money } from "../components/RunPanels";
import { fmtWhen } from "../format";
import { useAsync } from "../useAsync";

export function ProjectTile({ p, s }: { p: Project; s?: ProjectStats }) {
  return (
    <Link to={`/projects/${p.key}`} className="tile" style={{ color: "inherit", textDecoration: "none" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <b>{p.name}</b>
        {p.status === "locked" ? (
          <span className="chip old">Locked</span>
        ) : s?.active ? (
          <span className="chip ok">{s.active} active</span>
        ) : (
          <span className="chip old">Idle</span>
        )}
      </div>
      <span className="sub mono">
        {p.key} · {TRACKER_LABELS[p.tracker_type]} · <span className="tag-ag">{AGENT_LABELS[p.default_agent]}</span>
      </span>
      {s && s.total > 0 ? (
        <>
          <span className="tile-n">
            <strong>{s.total}</strong> {s.total === 1 ? "investigation" : "investigations"}
            {s.failed > 0 && <span className="muted"> · {s.failed} failed</span>}
          </span>
          <span className="tile-rc" aria-label="Root causes">
            <span className="lchip confirmed">{s.confirmed} Confirmed</span>
            <span className="lchip hypothesis">{s.hypothesis} Hypothesis</span>
            <span className="muted">{s.no_report} without report</span>
          </span>
          <span className="sub">
            Cost {money(s.cost)} · last {fmtWhen(s.last_at)}
          </span>
        </>
      ) : (
        <span className="sub">No investigations yet</span>
      )}
    </Link>
  );
}

export function Dashboard() {
  const { projects, investigations } = useShell();
  const list = projects.data ?? [];
  const stats = useAsync(api.stats, [investigations.data]);
  const byKey = new Map((stats.data ?? []).map((s) => [s.key, s]));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>
            Every investigation in all {list.length} {list.length === 1 ? "project" : "projects"}.
            Search, filter, open a report or continue an investigation in the chat.
          </p>
        </div>
        <Link className="btn-red" to="/new">
          + New investigation
        </Link>
      </div>

      {projects.error && <div className="notice">Couldn't load projects: {projects.error}</div>}

      <section aria-labelledby="proj-h" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h2 id="proj-h">Projects</h2>
        {list.length ? (
          <div className="grid4 tiles-row">
            {list.map((p) => (
              <ProjectTile key={p.id} p={p} s={byKey.get(p.key)} />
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

      <section aria-labelledby="inv-h" className="grow-sec">
        <h2 id="inv-h">Investigations</h2>
        <InvestigationSearch />
      </section>
    </main>
  );
}
