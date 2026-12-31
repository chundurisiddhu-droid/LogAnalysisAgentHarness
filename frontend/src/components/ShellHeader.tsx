import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { signOut } from "../companySignIn";
import { setUserName, useCompany, useUserName } from "../identity";
import { Menu } from "./Menu";
import { Release } from "./Release";

const DOCS = "https://github.com/chundurisiddhu-droid/LogAnalysisAgentHarness/tree/main/docs";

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
  // The name of a company account can't be changed here, only typed ones.
  const company = Boolean(useCompany());
  const leave = company ? () => void signOut() : () => setUserName(null);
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
        <Menu label={`Signed in as ${name}`} className="ph-me" button={name.slice(0, 1).toUpperCase()}>
          <div className="mn-n">
            Signed in as <strong>{name}</strong>
          </div>
          <button type="button" className="mn-i" onClick={leave}>
            {company ? "Sign out" : "Change name"}
          </button>
          <Link className="mn-i" to="/guide">
            User guide
          </Link>
          <Link className="mn-i" to="/guide/mcp">
            MCP guide
          </Link>
          <a className="mn-i" href={DOCS}>
            Documentation
          </a>
          <Link className="mn-i" to="/admin">
            LUMINA Admin
          </Link>
          <Release />
        </Menu>
      ) : (
        <div className="ph-r">
          <span>
            Signed in as <strong style={{ color: "#1a1a1a" }}>{name}</strong> ·{" "}
            <button className="linkish" onClick={leave}>
              {company ? "sign out" : "change"}
            </button>
          </span>
          <Link to="/guide">User guide</Link>
          <Link to="/guide/mcp">MCP guide</Link>
          <a href={DOCS}>Documentation</a>
          <Link to="/admin">LUMINA Admin</Link>
        </div>
      )}
    </header>
  );
}
