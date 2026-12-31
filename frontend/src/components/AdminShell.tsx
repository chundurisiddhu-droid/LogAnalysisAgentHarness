import { useEffect, useRef, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { loginApi } from "../api";
import { inText } from "../format";
import { useLogin } from "../identity";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { Release } from "./Release";

/** One line of the menu. ``badge`` is how much there needs someone. ``on``: also this page belongs to it. */
export function MenuLink({
  to,
  end,
  on = false,
  badge = 0,
  children,
}: {
  to: string;
  end?: boolean;
  on?: boolean;
  badge?: number;
  children: ReactNode;
}) {
  return (
    <NavLink className={({ isActive }) => `side${isActive || on ? " active" : ""}`} to={to} end={end}>
      <span className="side-t">{children}</span>
      {badge > 0 && (
        <span className="side-n" title={badge === 1 ? "One thing there needs you" : `${badge} things there need you`}>
          {badge}
        </span>
      )}
    </NavLink>
  );
}

/** Right after logging in: how long it lasts, and that it isn't only for this tab. */
function LoggedIn() {
  const { state, pathname, search } = useLocation();
  const navigate = useNavigate();
  const until = (state as { until?: string } | null)?.until;
  if (!until || !(Date.parse(until) > Date.now())) return null;
  return (
    <div className="sv-said" role="status">
      <Icon name="check" size={16} />
      <span>You are signed in until {inText(until)}, in every tab of this browser.</span>
      <button className="en-x" aria-label="Close" onClick={() => navigate(pathname + search, { replace: true })}>
        <Icon name="x" size={15} />
      </button>
    </div>
  );
}

/** The menu on the left and the page next to it, for LUMINA Admins, Project Admins and Graph Managers. */
export function AdminShell({
  home,
  title,
  who,
  role,
  byPassword,
  password,
  back,
  top,
  menu,
  children,
}: {
  /** Where the logo leads. */
  home: string;
  /** Under the name LUMINA. */
  title: string;
  who: string;
  role: string;
  /** Signed in with an ID and a password, so they can sign out here. */
  byPassword: boolean;
  /** How someone changes their own password. */
  password?: ReactNode;
  back: { to: string; text: string };
  /** Between the logo and the menu. */
  top?: ReactNode;
  menu: ReactNode;
  children: ReactNode;
}) {
  const login = useLogin();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const lines = useRef<HTMLDivElement>(null);

  // In a low window the menu scrolls: the page that is open stays in sight.
  useEffect(() => {
    lines.current?.querySelector(".side.active")?.scrollIntoView?.({ block: "nearest" });
  }, [pathname]);

  return (
    <div className="adm">
      <nav className="adm-nav" aria-label={title}>
        <Link to={home} className="adm-brand">
          <Logo size={34} />
          <span className="adm-brand-t">
            LUMINA <span>{title}</span>
          </span>
        </Link>
        {top}
        <div className="adm-menu" ref={lines}>
          {menu}
        </div>
        <div className="adm-me">
          <div>
            <strong className="adm-me-n" title={login ? `Your ID: ${login.login_id}` : undefined}>
              {who}
            </strong>
            {byPassword && (
              <button
                className="lk"
                onClick={() => {
                  navigate("/"); // else this page asks for a login at once
                  void loginApi.signOut();
                }}
              >
                Sign out
              </button>
            )}
          </div>
          <div>
            <span className="muted">{role}</span>
            {password}
          </div>
          <div>
            <Release short />
            <Link to={back.to}>{back.text}</Link>
          </div>
        </div>
      </nav>
      <main className="adm-main">
        <div className="adm-page">
          <LoggedIn />
          {children}
        </div>
      </main>
    </div>
  );
}
