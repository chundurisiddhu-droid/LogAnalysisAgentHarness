import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { adminApi } from "../../api";
import { needText } from "../../adminNeeds";
import { Dialog } from "../../components/Dialog";
import { Icon } from "../../components/Icon";
import { UploadDialog } from "../../components/setup/UploadDialog";
import { placeOf } from "../../components/setup/words";
import { count, inText } from "../../format";
import { partPage, partText } from "../../health";
import { useCompany } from "../../identity";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

// What the audit log has besides who signed in.
const CHANGES =
  "project,agent_setup,script,graph_version,tracker,model,settings,report_layout,person,mcp_key,investigation,code_question,release";

/** /admin: what needs someone, the usual jobs, how much each project is used, and what changed. */
export function AdminHome() {
  const { home, error } = useAdminHome();
  const company = useCompany();
  const last = useAsync(() => adminApi.audit({ entity: CHANGES, limit: 12 }));
  const [dialog, setDialog] = useState<"skill" | "graph" | null>(null);
  const navigate = useNavigate();
  // What is open with new code graphs is told for each project already.
  const broken = (home?.health ?? []).filter((p) => p.kind !== "graphs");
  const needs = [
    ...broken.map((p) => {
      const { title, text } = partText(p);
      return { key: p.id, level: p.state, title, text, button: "What to do", to: partPage(p.id) };
    }),
    ...(home?.needs ?? []).map((n, i) => ({ key: String(i), level: n.level, ...needText(n) })),
  ];
  const projects = [...(home?.projects ?? [])].sort((a, b) => b.investigations - a.investigations);
  const most = Math.max(1, ...projects.map((p) => p.investigations));
  const total = projects.reduce((sum, p) => sum + p.investigations, 0);

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Home</h1>
          <p>
            {!home ? " " : needs.length ? `${count(needs.length, "thing needs", "things need")} you.` : "Nothing needs you right now."}
          </p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      <div className="home">
        <section className="card home-card" aria-labelledby="home-needs">
          <h2 id="home-needs">Needs you</h2>
          <ul className="home-list">
            {needs.map((n) => (
              <li key={n.key} className="need">
                <span className={`need-dot ${n.level}`} aria-hidden="true" />
                <span className="need-t">
                  <b>{n.title}</b>
                  <span>{n.text}</span>
                </span>
                <Link className="btn" to={n.to} aria-label={`${n.button}: ${n.title}`}>
                  {n.button}
                </Link>
              </li>
            ))}
            {home && needs.length === 0 && (
              <li className="home-empty">Every project has its tickets and its code, and no script waits.</li>
            )}
          </ul>
        </section>
        <section className="card home-card home-jobs" aria-labelledby="home-jobs">
          <h2 id="home-jobs">Common jobs</h2>
          <div className="home-list">
            <button className="job" onClick={() => setDialog("skill")}>
              <span>
                <b>Upload a skill</b>
                <small>For one project, or for all</small>
              </span>
              <Icon name="right" />
            </button>
            <button className="job" disabled={!projects.length} onClick={() => setDialog("graph")}>
              <span>
                <b>Upload a code graph</b>
                <small>The zip that Graphify made of a project's code</small>
              </span>
              <Icon name="right" />
            </button>
            <Link className="job" to="/admin/projects/new">
              <span>
                <b>Add a project</b>
                <small>Name, tickets, then its code and skills</small>
              </span>
              <Icon name="right" />
            </Link>
            <Link className="job" to={company ? "/admin/people" : "/admin/people?add=1"}>
              <span>
                <b>{company ? "Give someone a role" : "Add a person"}</b>
                <small>{company ? "In a project, or for LUMINA" : "Who looks after a project, or LUMINA"}</small>
              </span>
              <Icon name="right" />
            </Link>
          </div>
        </section>
        <section className="card home-card" aria-labelledby="home-use">
          <div className="home-h">
            <h2 id="home-use">Investigations in the last 30 days</h2>
            {home && (
              <span className="muted">
                {total.toLocaleString("en-GB")} in all, {home.this_week.toLocaleString("en-GB")} this week, {home.running} running now
              </span>
            )}
          </div>
          <ul className="home-list bars">
            {projects.map((p) => (
              <li key={p.key}>
                <Link to={`/admin/projects/${p.key}`} className="use">
                  <span className="use-n" title={p.name}>
                    {p.name}
                  </span>
                  <span className="use-bar" aria-hidden="true">
                    {p.investigations > 0 && <span style={{ width: `${(p.investigations / most) * 100}%` }} />}
                  </span>
                  <span className="use-c">
                    {p.investigations.toLocaleString("en-GB")}
                    <span className="sr"> investigations</span>
                  </span>
                </Link>
              </li>
            ))}
            {home && projects.length === 0 && <li className="home-empty">No projects yet.</li>}
          </ul>
        </section>
        <section className="card home-card" aria-labelledby="home-last">
          <div className="home-h">
            <h2 id="home-last">Last changes</h2>
            <Link to="/admin/audit">Audit log</Link>
          </div>
          <ul className="home-list changes">
            {(last.data?.events ?? []).map((e) => (
              <li key={e.id}>
                <span>{e.summary}</span>
                <span className="muted">
                  {e.actor}, {inText(e.at)}
                </span>
              </li>
            ))}
            {last.data?.events.length === 0 && <li className="home-empty">Nothing yet.</li>}
          </ul>
        </section>
      </div>
      {dialog === "skill" && (
        <UploadDialog
          scope={projects[0]?.key ?? "global"}
          projects={projects}
          onClose={() => setDialog(null)}
          onDone={(done) => navigate(placeOf(done.scope, done.kind), { state: { said: done.said } })}
        />
      )}
      {dialog === "graph" && (
        <Dialog title="For which project is the code graph?" onClose={() => setDialog(null)}>
          <ul className="home-list pick-pr">
            {[...projects]
              .sort((a, b) => a.name.localeCompare(b.name))
              .map((p) => (
                <li key={p.key}>
                  <Link className="job" to={`/admin/projects/${p.key}/graph?upload=1`}>
                    <span>
                      <b>{p.name}</b>
                      <small>{p.graph_number ? `Agents use version ${p.graph_number}` : "It has none yet"}</small>
                    </span>
                    <Icon name="right" />
                  </Link>
                </li>
              ))}
          </ul>
        </Dialog>
      )}
    </>
  );
}
