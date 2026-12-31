import { Link, useParams } from "react-router-dom";
import { useAccess } from "../access";
import { TRACKER_LABELS } from "../api";
import { useIsAdmin, useMyProjects } from "../identity";
import { pageOf } from "../roles";
import { useShell } from "../components/AppShell";
import { graphText } from "../components/GraphLine";
import { InvestigationSearch } from "../components/InvestigationSearch";
import { AskHere } from "./AskForAccess";

export function ProjectPage() {
  const { key } = useParams();
  const { projects } = useShell();
  const { state: access } = useAccess();
  const p = projects.data?.find((x) => x.key === key);
  const admin = useIsAdmin();
  const role = useMyProjects().find((r) => r.project_key === key)?.role;

  // There is one, and it isn't theirs.
  const other = access?.projects.find((x) => x.key === key && !x.open);
  if (other && access)
    return (
      <main className="page">
        <div className="page-head">
          <h1>{other.name}</h1>
        </div>
        <section className="ecard pa-in" aria-label="Access">
          <AskHere state={access} project={other} it="the project" />
        </section>
      </main>
    );
  if (!p) {
    return (
      <main className="page">
        {projects.loading ? (
          <p className="muted">Loading…</p>
        ) : (
          <div className="empty">
            No project with key {key}. <Link to="/">Back to the dashboard</Link>
          </div>
        )}
      </main>
    );
  }

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>{p.name}</h1>
          <p>
            <span className="mono">{p.key}</span> · {TRACKER_LABELS[p.tracker_type]}
            {p.default_model && <> · runs with {p.default_model.name}</>}
          </p>
          <p title={p.graph?.label}>
            {graphText(p.graph, "No code graph yet: investigations work from the logs only")}
          </p>
        </div>
        <div className="inv-actions">
          {(admin || role) && (
            <Link className="ebtn" to={pageOf(p.key, admin ? "lumina_admin" : role!)}>
              Manage project
            </Link>
          )}
          {p.status !== "locked" && (
            <Link className="btn-red" to={`/new?project=${p.key}`}>
              + New investigation
            </Link>
          )}
        </div>
      </div>
      {p.status === "locked" && (
        <div className="notice">
          <strong>This project is locked.</strong> No new investigations can start; its reports
          stay readable.
          {p.locked_reason && <> Reason: {p.locked_reason}</>}
        </div>
      )}
      {p.description && <p style={{ margin: 0, maxWidth: 760 }}>{p.description}</p>}
      <InvestigationSearch key={p.key} lockProject={p.key} showProject={false} />
    </main>
  );
}
