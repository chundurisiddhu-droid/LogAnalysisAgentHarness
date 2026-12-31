import { useEffect, useRef } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { adminApi, trackersApi, type AdminProject as Project, type SetupPage } from "../../api";
import { CodeGraph, useGraphPage } from "../../components/CodeGraph";
import { FeedbackResults } from "../../components/FeedbackResults";
import { Icon } from "../../components/Icon";
import { SetupView } from "../../components/setup/SetupView";
import { useSetupPage } from "../../components/setup/useSetupPage";
import { Tabs } from "../../components/Tabs";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";
import { ProjectState } from "./AdminProjects";
import { Overview } from "./project/Overview";
import { People } from "./project/People";
import { Settings } from "./project/Settings";
import { SourceCode } from "./project/SourceCode";
import { Tickets } from "./project/Tickets";

const PARTS = ["", "tickets", "graph", "source", "skills", "feedback", "people", "settings"];

function Graph({ projectKey, onChanged }: { projectKey: string; onChanged: () => void }) {
  const { page, error, load } = useGraphPage(projectKey);
  const [params] = useSearchParams();
  // The page asks again every few seconds while a check runs: say so only when something is different.
  const now = page && page.versions.map((v) => `${v.number} ${v.status} ${v.source_state}`).join();
  const was = useRef(now);
  useEffect(() => {
    if (was.current && was.current !== now) onChanged();
    was.current = now;
  }, [now, onChanged]);
  return (
    <>
      {error && <div className="error">{error}</div>}
      {page && <CodeGraph page={page} reload={load} upload={params.has("upload")} />}
    </>
  );
}

function Skills({
  projectKey,
  projects,
  onChanged,
}: {
  projectKey: string;
  projects: Project[];
  onChanged: () => void;
}) {
  const { page, setPage, error, load } = useSetupPage(projectKey);
  const changed = (next: SetupPage) => {
    setPage(next);
    onChanged();
  };
  return (
    <>
      {error && <div className="error">{error}</div>}
      {page && <SetupView scope={projectKey} page={page} setPage={changed} reload={load} projects={projects} />}
    </>
  );
}

/** /admin/projects/:key: everything about one project, in tabs that each have an address. */
export function AdminProject() {
  const { key = "", part = "" } = useParams();
  const { search, state } = useLocation();
  const navigate = useNavigate();
  const projects = useAsync(() => adminApi.projects());
  const trackers = useAsync(trackersApi.list);
  const { home, reload } = useAdminHome();
  const project = projects.data?.find((p) => p.key === key);
  const said = (state as { said?: string } | null)?.said;

  useEffect(() => {
    document.querySelector(".adm-main")?.scrollTo?.(0, 0);
  }, [key, part]);

  if (!projects.data) return projects.error ? <div className="error">{projects.error}</div> : null;
  if (!project) {
    // An address from before release 0.26 has the ID instead of the key.
    const same = projects.data.find((p) => p.id === key || p.key === key.toUpperCase());
    if (same) return <Navigate to={`/admin/projects/${same.key}${part && `/${part}`}${search}`} replace />;
    return (
      <div className="none">
        There is no project {key}. <Link to="/admin/projects">All projects</Link>
      </div>
    );
  }
  if (!PARTS.includes(part)) return <Navigate to={`/admin/projects/${key}`} replace />;

  const tracker = trackers.data?.find((t) => t.id === project.tracker?.id);
  const needs = (home?.needs ?? []).filter((n) => n.project_key === key);
  const has = (...kinds: string[]) => needs.some((n) => kinds.some((k) => n.kind.startsWith(k)));
  const at = `/admin/projects/${key}`;
  const use = home?.projects.find((p) => p.key === key);
  const saved = () => {
    projects.reload();
    reload();
  };
  return (
    <>
      <div className="adm-head">
        <div>
          <Link className="back" to="/admin/projects">
            <Icon name="back" size={15} />
            All projects
          </Link>
          <div className="pr-title">
            <h1 title={project.name}>{project.name}</h1>
            <span className="mono">{project.key}</span>
            {project.status !== "active" && <ProjectState p={project} />}
          </div>
        </div>
        <div className="head-acts">
          <label className="pr-go">
            Go to
            <select
              aria-label="Go to another project"
              value={key}
              onChange={(e) => navigate(`/admin/projects/${e.target.value}${part && `/${part}`}`)}
            >
              {projects.data.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <Link className="btn" to={`/projects/${key}`}>
            Open in LUMINA
          </Link>
        </div>
      </div>
      <Tabs
        label="Parts of the project"
        tabs={[
          { to: at, name: "Overview" },
          { to: `${at}/tickets`, name: "Tickets and files", dot: has("no_tracker") || tracker?.state?.ok === false },
          { to: `${at}/graph`, name: "Code graph", dot: has("graph_", "no_graph") },
          { to: `${at}/source`, name: "Source code", dot: !!use?.source_on && (!use.source_lines || !use.source_fits) },
          { to: `${at}/skills`, name: "Skills and instructions", dot: has("not_live", "scripts") },
          { to: `${at}/feedback`, name: "Root cause feedback" },
          { to: `${at}/people`, name: "People", dot: has("access_") },
          { to: `${at}/settings`, name: "Settings" },
        ]}
      />
      {part === "" && said && (
        <div className="sv-said" role="status">
          <Icon name="check" size={16} />
          <span>{said}</span>
        </div>
      )}
      {part === "" && (
        <Overview
          key={key}
          project={project}
          use={use}
          needs={needs}
          tracker={tracker}
        />
      )}
      {part === "tickets" && trackers.data && (
        <Tickets
          key={key}
          project={project}
          trackers={trackers.data}
          onSaved={saved}
          onTested={() => {
            trackers.reload();
            reload();
          }}
        />
      )}
      {part === "graph" && <Graph key={key} projectKey={key} onChanged={reload} />}
      {part === "source" && <SourceCode key={key} projectKey={key} name={project.name} onChanged={reload} />}
      {part === "skills" && <Skills key={key} projectKey={key} projects={projects.data} onChanged={reload} />}
      {part === "feedback" && <FeedbackResults key={key} project={key} />}
      {part === "people" && <People key={key} project={project} />}
      {part === "settings" && <Settings key={key} project={project} onSaved={saved} />}
      {trackers.error && part !== "graph" && <div className="error">{trackers.error}</div>}
    </>
  );
}
