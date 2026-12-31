import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { loginApi, ROLE_LABELS } from "../api";
import { signOut } from "../companySignIn";
import { setUserName, useCompany, useIsAdmin, useLogin, useMyProjects, useUserName } from "../identity";
import { LOGIN_PAGE, pageOf } from "../roles";
import { Icon } from "./Icon";
import { Menu } from "./Menu";
import { Release } from "./Release";

const DOCS = "https://github.com/chundurisiddhu-droid/LogAnalysisAgentHarness/tree/main/docs";

/** The way to what this person looks after, for nobody else: their project, a list of them, or LUMINA Admin.
 * ``rows``: as lines of a menu. */
function Mine({ rows = false }: { rows?: boolean }) {
  const admin = useIsAdmin();
  const mine = useMyProjects();
  const own = rows ? "mn-i" : "ebtn sm ph-mine";
  if (admin)
    return (
      <Link className={own} to="/admin">
        LUMINA Admin
      </Link>
    );
  if (mine.length === 0) return null;
  const list = mine.map((r) => (
    <Link className="mn-i" key={r.project_key} to={pageOf(r.project_key, r.role)}>
      {rows ? `Manage ${r.project_name}` : r.project_name}
      <small>{ROLE_LABELS[r.role]}</small>
    </Link>
  ));
  if (rows) return <>{list}</>;
  if (mine.length === 1)
    return (
      <Link className={own} to={pageOf(mine[0].project_key, mine[0].role)} title={mine[0].project_name}>
        Manage my project
      </Link>
    );
  return (
    <Menu
      label="Manage my projects"
      className={own}
      button={
        <>
          Manage my projects
          <Icon name="down" size={14} />
        </>
      }
    >
      {list}
    </Menu>
  );
}

/** The row on top of every engineer screen: the button that hides the sidebar, what the screen
 * is, and who is signed in. ``slim`` is for the investigation page, whose conversation needs the
 * height: the page puts its title and buttons in this row, and the links go behind the name. */
export function ShellHeader({
  sidebar,
  toggleSidebar,
  slim = false,
  children,
}: {
  sidebar: boolean;
  toggleSidebar: () => void;
  slim?: boolean;
  children: ReactNode;
}) {
  const name = useUserName() ?? "";
  const company = Boolean(useCompany());
  const login = useLogin();
  // A name that was typed can be changed. One that came with an account or an ID can only sign out.
  const typed = !company && !login;
  const leave = company ? () => void signOut() : login ? () => void loginApi.signOut() : () => setUserName(null);
  return (
    <header className={slim ? "ph slim" : "ph"}>
      <button
        type="button"
        className="ph-menu"
        aria-label={sidebar ? "Hide the sidebar" : "Show the sidebar"}
        title={sidebar ? "Hide the sidebar" : "Show the sidebar"}
        aria-expanded={sidebar}
        aria-controls="sidebar"
        onClick={toggleSidebar}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M4 7h16M4 12h16M4 17h16" />
        </svg>
      </button>
      {children}
      {slim ? (
        <Menu
          label={`${typed ? "Your name:" : "Signed in as"} ${name}`}
          className="ph-me"
          button={name.slice(0, 1).toUpperCase()}
        >
          <div className="mn-n">
            {typed ? "Your name:" : "Signed in as"} <strong>{name}</strong>
          </div>
          <button type="button" className="mn-i" onClick={leave}>
            {typed ? "Change name" : "Sign out"}
          </button>
          <Mine rows />
          {typed && (
            <Link className="mn-i" to={LOGIN_PAGE}>
              Admin login
            </Link>
          )}
          <Link className="mn-i" to="/guide">
            User guide
          </Link>
          <Link className="mn-i" to="/guide/mcp">
            MCP guide
          </Link>
          <a className="mn-i" href={DOCS}>
            Documentation
          </a>
          <Release />
        </Menu>
      ) : (
        <div className="ph-r">
          <Link to="/guide">User guide</Link>
          <Link to="/guide/mcp">MCP guide</Link>
          <a href={DOCS}>Documentation</a>
          <span className="ph-you">
            <span className="ph-name" title={name}>
              {typed ? "Your name:" : "Signed in as"} <strong>{name}</strong>
            </span>{" "}
            ·{" "}
            <button className="linkish" onClick={leave}>
              {typed ? "change" : "sign out"}
            </button>
          </span>
          {typed && (
            <Link className="ebtn sm" to={LOGIN_PAGE}>
              Admin login
            </Link>
          )}
          <Mine />
        </div>
      )}
    </header>
  );
}
