import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useMatch, useNavigate, useOutletContext } from "react-router-dom";
import { useAccess } from "../access";
import { api, skillsApi, type DeleteMode, type InvestigationBrief, type Project } from "../api";
import { fmtWhen } from "../format";
import { useIsAdmin } from "../identity";
import { useAsync, type AsyncState } from "../useAsync";
import { StartCards } from "../starting/StartCards";
import { isAtWork, openId, runsText, startOf, statusOf } from "../runs";
import { useStoredFlag } from "../useStoredFlag";
import { ContactButton } from "./Contact";
import { AskDialog } from "./AskAccess";
import { DeleteInvestigationDialog, whyNotDelete } from "./DeleteInvestigation";
import { Icon } from "./Icon";
import { STATUS_LABELS } from "./InvestigationsTable";
import { Logo } from "./Logo";
import { Release } from "./Release";
import { ShellHeader } from "./ShellHeader";

export interface ShellContext {
  projects: AsyncState<Project[]>;
  investigations: AsyncState<InvestigationBrief[]>;
  reloadInvestigations: () => void;
  /** Goes up when something is deleted in the sidebar: the page may show some of it. */
  deletions: number;
  /** Whether the sidebar is shown; this browser remembers it. */
  sidebar: boolean;
  toggleSidebar: () => void;
  /** Opens the dialog that asks for another project, when there is one to ask for (F-56). */
  askForMore: (() => void) | null;
}

export function useShell() {
  return useOutletContext<ShellContext>();
}

const TITLES: Record<string, string> = {
  "/": "Home",
  "/investigations": "Investigations",
  "/new": "New investigation",
  "/skill-builder": "Skill builder",
  "/guide": "User guide",
  "/guide/mcp": "MCP guide",
};

const NEWEST = 200;

/** Sidebar + header of the engineer screens, in the prototype's layout. */
export function AppShell() {
  const projects = useAsync(api.projects);
  const investigations = useAsync(() => api.investigations({ limit: NEWEST }));
  const location = useLocation();
  // Only the newest ones are in the list: when there are more, LUMINA counts them.
  const more = (investigations.data?.length ?? 0) >= NEWEST;
  const counts = useAsync(() => (more ? api.stats() : Promise.resolve([])), [more, location.pathname]);
  const navigate = useNavigate();
  const admin = useIsAdmin();
  const [sidebar, setSidebar] = useStoredFlag("lumina.sidebar", true);
  const toggleSidebar = () => setSidebar(!sidebar);
  // The investigation page and a skill chat put their own title and buttons in the header.
  const investigation = useMatch("/investigations/:id") !== null;
  const skillChat = useMatch("/skill-builder/:key/:id") !== null;
  const ownHeader = investigation || skillChat;
  const builder = useAsync(skillsApi.news);
  const list = projects.data ?? [];
  const all = investigations.data ?? [];
  const active = all.filter((i) => isAtWork(statusOf(i)));
  const recent = all.slice(0, 12);
  const [, inProjects, projectKey] = location.pathname.split("/");
  const isOpen = (i: InvestigationBrief) =>
    inProjects === "investigations" && (i.run_group?.ids ?? [i.id]).includes(projectKey);
  const current = inProjects === "projects" ? list.find((p) => p.key === projectKey) : undefined;
  const subtitle = TITLES[location.pathname] ?? current?.name ?? "";
  const reload = investigations.reload;
  const reloadNews = builder.reload;
  // The dialog is not part of the list: the list reloads, and the investigation can leave it meanwhile.
  const [deleting, setDeleting] = useState<InvestigationBrief | null>(null);
  const [deletions, setDeletions] = useState(0);
  const { state: access } = useAccess();
  const [asking, setAsking] = useState(false);
  const askForMore = access?.projects.some((p) => !p.open) ? () => setAsking(true) : null;
  const requests = access?.decides.reduce((sum, d) => sum + d.waiting, 0) ?? 0;
  const decides = access?.decides.find((d) => d.waiting > 0) ?? access?.decides[0];

  // Keep the sidebar's counts fresh while people start and finish investigations.
  useEffect(() => {
    const timer = window.setInterval(() => {
      reload();
      reloadNews();
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [reload, reloadNews]);
  useEffect(() => {
    reload();
    reloadNews();
  }, [location.pathname, reload, reloadNews]);

  // Somebody gave this person another project, or took one away.
  const open = access?.projects.filter((p) => p.open).map((p) => p.key).join();
  const opened = useRef(open);
  const reloadProjects = projects.reload;
  useEffect(() => {
    if (opened.current !== undefined && open !== undefined && opened.current !== open) {
      reloadProjects();
      reload();
    }
    opened.current = open;
  }, [open, reloadProjects, reload]);

  function projectCount(p: Project) {
    if (p.status === "locked") return "locked";
    const n = active.filter((i) => i.project_key === p.key).length;
    if (n) return `${n} active`;
    return String(counts.data?.find((c) => c.key === p.key)?.total ?? all.filter((i) => i.project_key === p.key).length);
  }

  function deleted(inv: InvestigationBrief, mode: DeleteMode, onlyRun: boolean) {
    reload();
    const pageGone = mode === "all" && (onlyRun ? projectKey === inv.id : isOpen(inv));
    if (!pageGone) return setDeletions((n) => n + 1);
    const left = onlyRun && inv.run_group?.ids.find((id) => id !== inv.id);
    navigate(left ? `/investigations/${left}` : "/investigations");
  }

  /** Delete, on what this person may delete. While it works the button says why it can't be. */
  function deleteButton(i: InvestigationBrief) {
    if (!admin && !i.mine) return null;
    const why = whyNotDelete(i, admin);
    return (
      <button
        type="button"
        className="ps-del"
        aria-label={`Delete ${i.ticket_key ?? "Local"} ${i.title}`}
        title={why ?? "Delete this investigation"}
        disabled={why !== null}
        onClick={() => setDeleting(i)}
      >
        <Icon name="trash" size={15} />
      </button>
    );
  }

  return (
    <div className="app">
      <aside className="ps" id="sidebar" aria-label="LUMINA" hidden={!sidebar}>
        <Link className="ps-brand" to="/">
          <Logo size={34} />
          <span>
            <b>LUMINA</b>
            <small>Analysis workbench</small>
          </span>
        </Link>
        <nav className="ps-nav" aria-label="Main">
          <NavLink className="ps-link" to="/" end>
            <span>Home</span>
          </NavLink>
          <NavLink className="ps-link" to="/investigations">
            <span>Investigations</span>
          </NavLink>
          {builder.data?.on && (
            <NavLink className="ps-link" to="/skill-builder">
              <span>Skill builder</span>
              {builder.data.news > 0 && (
                <span className="kb-badge" title="An admin decided on a skill of yours">
                  {builder.data.news}
                </span>
              )}
            </NavLink>
          )}
          {decides && (
            <NavLink className="ps-link" to={`/people/${decides.key}`}>
              <span>Access requests</span>
              {requests > 0 && (
                <span className="kb-badge" title={requests === 1 ? "Somebody waits for your answer" : `${requests} people wait for your answer`}>
                  {requests}
                </span>
              )}
            </NavLink>
          )}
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
          {askForMore && (
            <button type="button" className="ps-proj pa-more" onClick={askForMore}>
              <span>Ask for another project</span>
            </button>
          )}
        </nav>
        <div className="ps-h">
          Recent <span>{recent.length}</span>
        </div>
        <nav className="ps-list" aria-label="Recent investigations">
          {recent.map((i) => (
            <div key={i.run_group?.ids[0] ?? i.id} className="ps-item">
              <Link
                to={`/investigations/${openId(i)}`}
                className={isOpen(i) ? "ps-rec active" : "ps-rec"}
                aria-current={isOpen(i) ? "page" : undefined}
              >
                <span className="ps-rec-t">
                  <b className="mono">{i.ticket_key ?? "Local"}</b>
                  <span className={`st ${statusOf(i)}`}>{STATUS_LABELS[statusOf(i)].toLowerCase()}</span>
                </span>
                <span className="ps-rec-s" title={i.project_name}>
                  {fmtWhen(startOf(i).at)} · {i.run_group && `${runsText(i)} · `}
                  {i.files_deleted_at && "log files deleted · "}
                  {i.project_name}
                </span>
              </Link>
              {deleteButton(i)}
            </div>
          ))}
          {!recent.length && (
            <span>{investigations.data || investigations.error ? "Investigations show up here." : "Loading…"}</span>
          )}
        </nav>
        <div className="ps-foot">
          <NavLink className="ps-new" to={current ? `/new?project=${current.key}` : "/new"}>
            + New investigation
          </NavLink>
          <div className="ps-rel">
            <Release />
            <ContactButton />
          </div>
        </div>
      </aside>
      <div className="main">
        {!ownHeader && (
          <ShellHeader sidebar={sidebar} toggleSidebar={toggleSidebar}>
            <div className="ph-h">
              <div className="ph-t">Log analysis</div>
              <div className="ph-s">{subtitle}</div>
            </div>
          </ShellHeader>
        )}
        <div className="pc">
          <Outlet
            context={
              {
                projects,
                investigations,
                reloadInvestigations: reload,
                deletions,
                sidebar,
                toggleSidebar,
                askForMore,
              } satisfies ShellContext
            }
          />
        </div>
        <StartCards />
      </div>
      {deleting && (
        <DeleteInvestigationDialog
          inv={deleting}
          onDeleted={(mode, onlyRun) => deleted(deleting, mode, onlyRun)}
          onClose={() => setDeleting(null)}
        />
      )}
      {asking && access && <AskDialog state={access} onClose={() => setAsking(false)} />}
    </div>
  );
}
