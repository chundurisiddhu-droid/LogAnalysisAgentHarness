import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation, useOutletContext } from "react-router-dom";
import { api, type InvestigationBrief, type Project } from "../api";
import { fmtWhen } from "../format";
import { setUserName, useUserName } from "../identity";
import { useAsync, type AsyncState } from "../useAsync";
import { STATUS_LABELS } from "./InvestigationsTable";
import { Logo } from "./Logo";
import { ACTIVE } from "./TicketDialog";

export interface ShellContext {
  projects: AsyncState<Project[]>;
  investigations: AsyncState<InvestigationBrief[]>;
  reloadInvestigations: () => void;
}

export function useShell() {
  return useOutletContext<ShellContext>();
}

const TITLES: Record<string, string> = {
  "/": "Dashboard",
  "/investigations": "Investigations",
  "/active": "Active runs",
  "/new": "New investigation",
};

/** Sidebar + header of the engineer screens, in the prototype's layout. */
export function AppShell() {
  const name = useUserName();
  const projects = useAsync(api.projects);
  const investigations = useAsync(() => api.investigations({ limit: 200 }));
  const location = useLocation();
  const list = projects.data ?? [];
  const all = investigations.data ?? [];
  const active = all.filter((i) => ACTIVE.has(i.status));
  const recent = all.slice(0, 12);
  const current = list.find((p) => location.pathname === `/projects/${p.key}`);
  const subtitle =
    TITLES[location.pathname] ??
    current?.name ??
    (location.pathname.startsWith("/investigations/") ? "Investigation" : "");
  const reload = investigations.reload;

  // Keep the sidebar's counts fresh while people start and finish investigations.
  useEffect(() => {
    const timer = window.setInterval(reload, 15_000);
    return () => window.clearInterval(timer);
  }, [reload]);
  useEffect(() => {
    reload();
  }, [location.pathname, reload]);

  function projectCount(p: Project) {
    if (p.status === "locked") return "locked";
    const n = active.filter((i) => i.project_key === p.key).length;
    if (n) return `${n} active`;
    return String(all.filter((i) => i.project_key === p.key).length);
  }

  return (
    <div className="app">
      <aside className="ps" aria-label="LUMINA">
        <Link className="ps-brand" to="/">
          <Logo size={34} />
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
            <span className="ps-n">{active.length}</span>
          </NavLink>
        </nav>
        <div className="ps-h">
          Projects <span>{list.length}</span>
        </div>
        <nav className="ps-projects" aria-label="Projects" tabIndex={0}>
          {list.map((p) => (
            <NavLink key={p.id} className="ps-proj" to={`/projects/${p.key}`}>
              <span title={p.name}>{p.name}</span>
              <span className="ps-cnt">{projectCount(p)}</span>
            </NavLink>
          ))}
          {projects.loading && !list.length && <span className="ps-proj muted">Loading…</span>}
          {!projects.loading && !list.length && (
            <span className="ps-proj muted">No projects yet</span>
          )}
        </nav>
        <div className="ps-h">
          Recent <span>{recent.length}</span>
        </div>
        <nav className="ps-list" aria-label="Recent investigations">
          {recent.map((i) => (
            <NavLink key={i.id} to={`/investigations/${i.id}`} className="ps-rec">
              <span className="ps-rec-t">
                <b className="mono">{i.ticket_key ?? "Local"}</b>
                <span className={`st ${i.status}`}>{STATUS_LABELS[i.status].toLowerCase()}</span>
              </span>
              <span className="ps-rec-s" title={i.project_name}>
                {fmtWhen(i.created_at)} · {i.project_name}
              </span>
            </NavLink>
          ))}
          {!recent.length && (
            <span>{investigations.data || investigations.error ? "Investigations show up here." : "Loading…"}</span>
          )}
        </nav>
        <div className="ps-foot">
          <NavLink className="ps-new" to={current ? `/new?project=${current.key}` : "/new"}>
            + New investigation
          </NavLink>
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
          <Outlet
            context={{ projects, investigations, reloadInvestigations: reload } satisfies ShellContext}
          />
        </div>
      </div>
    </div>
  );
}
