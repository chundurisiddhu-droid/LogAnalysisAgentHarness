import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { adminApi, TRACKER_LABELS, type AdminProject, type AdminProjectUse } from "../../api";
import { Icon } from "../../components/Icon";
import { fmtDay } from "../../format";
import { fmtLines } from "../../sourceTree";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

export function ProjectState({ p }: { p: AdminProject }) {
  if (p.status === "deleted") return <span className="tag fail">Deleted{p.keep_reports ? ", reports kept" : ""}</span>;
  if (p.status === "locked") return <span className="tag warn">Locked</span>;
  return <span className="tag ok">Active</span>;
}

/** Does the agent get the source code of the project? */
function SourceState({ use }: { use: AdminProjectUse }) {
  const text = !use.graph_number
    ? "Needs a code graph first"
    : !use.source_on
      ? "The graph only"
      : !use.source_lines
        ? "None for this graph"
        : `${fmtLines(use.source_lines)} lines${use.source_fits ? "" : ", other code"}`;
  const open = use.source_on && (!use.source_lines || !use.source_fits);
  return (
    <>
      <span className={`tag ${!use.source_on ? "old" : open ? "warn" : "ok"}`}>{use.source_on ? "On" : "Off"}</span>
      <span className="sub nowrap">{text}</span>
    </>
  );
}

/** /admin/projects: all projects. A click on one opens its page, which has everything about it. */
export function AdminProjects() {
  const [showDeleted, setShowDeleted] = useState(false);
  const projects = useAsync(() => adminApi.projects(showDeleted), [showDeleted]);
  const { home } = useAdminHome();
  const navigate = useNavigate();

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Projects</h1>
          <p>Click a project to see everything that belongs to it, on one page.</p>
        </div>
        <div className="head-acts">
          <label className="toggle">
            <input type="checkbox" checked={showDeleted} onChange={(e) => setShowDeleted(e.target.checked)} />
            Show deleted
          </label>
          <Link className="btn pri" to="/admin/projects/new">
            <Icon name="plus" size={16} />
            Add a project
          </Link>
        </div>
      </div>
      {projects.error && <div className="error">{projects.error}</div>}
      <section className="card scroll" aria-label="Projects">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Project</th>
              <th scope="col">Tickets from</th>
              <th scope="col">Code graph</th>
              <th scope="col" className="nowrap">
                Source code
              </th>
              <th scope="col" className="num nowrap">
                Own skills
              </th>
              <th scope="col" className="num nowrap">
                Last 30 days
              </th>
              <th scope="col">State</th>
            </tr>
          </thead>
          <tbody>
            {(projects.data ?? []).map((p) => {
              const deleted = p.status === "deleted";
              const use = home?.projects.find((u) => u.key === p.key);
              const open = `/admin/projects/${p.key}`;
              return (
                <tr key={p.id} className={deleted ? undefined : "pick"} onClick={() => !deleted && navigate(open)}>
                  <th scope="row" className="long wide">
                    {deleted ? (
                      p.name
                    ) : (
                      <Link className="pr-link" to={open} onClick={(e) => e.stopPropagation()}>
                        {p.name}
                      </Link>
                    )}{" "}
                    <span className="mono muted">{p.key}</span>
                    {p.locked_reason && <div className="sub">{p.locked_reason}</div>}
                  </th>
                  <td className="long">
                    {p.tracker?.name ?? (
                      <>
                        <span className="tag warn">Not connected</span> <span className="muted">{TRACKER_LABELS[p.tracker_type]}</span>
                      </>
                    )}
                  </td>
                  <td>
                    {!use || deleted ? null : use.graph_number ? (
                      <>
                        Version {use.graph_number}
                        {use.graph_code_date && <span className="sub nowrap">Code of {fmtDay(use.graph_code_date)}</span>}
                      </>
                    ) : (
                      <span className="tag warn">None yet</span>
                    )}
                  </td>
                  <td>{use && !deleted && <SourceState use={use} />}</td>
                  <td className="num">{!deleted && use?.skills}</td>
                  <td className="num">{!deleted && use?.investigations.toLocaleString("en-GB")}</td>
                  <td>
                    <ProjectState p={p} />
                  </td>
                </tr>
              );
            })}
            {projects.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="none">
                  No projects yet. <Link to="/admin/projects/new">Add the first one</Link>.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </>
  );
}
