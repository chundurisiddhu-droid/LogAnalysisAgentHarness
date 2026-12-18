import { Link, NavLink, Outlet, useLocation, useOutletContext } from "react-router-dom";
import { api, type Project } from "../api";
import { setUserName, useUserName } from "../identity";
import { useAsync, type AsyncState } from "../useAsync";
import { Sun } from "./Sun";

export interface ShellContext {
  projects: AsyncState<Project[]>;
}

export function useShell() {
  return useOutletContext<ShellContext>();
}

const TITLES: Record<string, string> = {
  "/": "Dashboard",
  "/investigations": "Investigations",
  "/active": "Active runs",
};

/** Sidebar + header of the engineer screens, in the prototype's layout. */
export function AppShell() {
  const name = useUserName();
  const projects = useAsync(api.projects);
  const location = useLocation();
  const list = projects.data ?? [];
  const subtitle =
    TITLES[location.pathname] ??
    list.find((p) => location.pathname === `/projects/${p.key}`)?.name ??
    "";

  return (
    <div className="app">
      <aside className="ps" aria-label="LUMINA">
        <Link className="ps-brand" to="/">
          <Sun />
          <span>
            <b>LUMINA</b>
            <small>Analysis workbench</small>
          </span>
        </Link>
        <nav className="ps-nav" aria-label="Main">
          <NavLink className="ps-link" to="/" end>
            <span>Dashboard</span>
          </NavLink>
          <NavLink className="ps-link" to="/investigations">
            <span>Investigations</span>
          </NavLink>
          <NavLink className="ps-link" to="/active">
            <span>Active runs</span>
            <span className="ps-n">0</span>
          </NavLink>
        </nav>
        <div className="ps-h">
          Projects <span>{list.length}</span>
        </div>
        <nav className="ps-projects" aria-label="Projects" tabIndex={0}>
          {list.map((p) => (
            <NavLink key={p.id} className="ps-proj" to={`/projects/${p.key}`}>
              <span>{p.name}</span>
              <span className="ps-cnt">{p.status === "locked" ? "locked" : "0"}</span>
            </NavLink>
          ))}
          {projects.loading && !list.length && <span className="ps-proj muted">Loading…</span>}
          {!projects.loading && !list.length && (
            <span className="ps-proj muted">No projects yet</span>
          )}
        </nav>
        <div className="ps-h">
          Recent <span>0</span>
        </div>
        <div className="ps-list">Investigations you open show up here.</div>
        <div className="ps-foot">
          <button
            className="ps-new"
            disabled
            title="New investigation comes with ticket intake (phase 2)"
          >
            + New investigation
          </button>
        </div>
      </aside>
      <div className="main">
        <header className="ph">
          <div>
            <div className="ph-t">Log analysis</div>
            <div className="ph-s">{subtitle}</div>
          </div>
          <div className="ph-r">
            <span>
              Signed in as <strong style={{ color: "#1a1a1a" }}>{name}</strong> ·{" "}
              <button className="linkish" onClick={() => setUserName(null)}>
                change
              </button>
            </span>
            <a href="https://github.com/chundurisiddhu-droid/LogAnalysisAgentHarness/tree/main/docs">
              Documentation
            </a>
            <Link to="/admin">LUMINA Admin</Link>
          </div>
        </header>
        <div className="pc">
          <Outlet context={{ projects } satisfies ShellContext} />
        </div>
      </div>
    </div>
  );
}
