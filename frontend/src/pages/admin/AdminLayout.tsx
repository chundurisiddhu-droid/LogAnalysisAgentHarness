import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { adminApi, ApiError, graphApi, loginApi, signInApi, type AdminSession } from "../../api";
import { askCompany, goSignIn } from "../../companySignIn";
import { Gate, YourPages } from "../../components/Gate";
import { LoginForm } from "../../components/LoginForm";
import { Logo } from "../../components/Logo";
import { Release } from "../../components/Release";
import { count } from "../../format";
import { needsYou } from "../../graphUpdates";
import { getLogin, setLogin, useCompany, useIsAdmin, useLogin } from "../../identity";
import { useAsync } from "../../useAsync";

/** For whoever isn't a LUMINA Admin, or hasn't signed in yet. With company sign-in on, people have
 * the role with their company account, and an ID is there for the day that sign-in is down (F-40). */
function Locked() {
  const status = useAsync(adminApi.status);
  const company = useCompany();
  const login = useLogin();
  const { pathname } = useLocation();
  const [byId, setById] = useState(false);

  // Someone may have been given the role since this tab was opened.
  useEffect(() => void askCompany(), []);

  return (
    <Gate
      title="LUMINA Admin"
      about="Projects, models and limits, people, the agent setup, and the audit log"
      home="/admin"
      back={{ to: "/", text: "Back to the dashboard" }}
    >
      {login ? (
        <>
          <p>
            You are signed in as <strong>{login.name}</strong>, who isn't a LUMINA Admin. Someone who is can give
            you that role, on the page People.
          </p>
          <YourPages login={login} />
          <button className="btn gate-other" onClick={() => void loginApi.signOut()}>
            Sign in with another ID
          </button>
        </>
      ) : company && !byId ? (
        <>
          {company.name ? (
            <p>
              You are signed in as <strong>{company.name}</strong>, who isn't a LUMINA Admin. Someone who is can
              give you that role, on the page People.
            </p>
          ) : (
            <button className="go" onClick={() => goSignIn(pathname)}>
              Sign in with your company account
            </button>
          )}
          <p className="note">
            Is the company sign-in down, or is nobody left who is a LUMINA Admin?{" "}
            <button className="lk" onClick={() => setById(true)}>
              Use an ID and a password
            </button>
          </p>
        </>
      ) : status.data && !status.data.has_login ? (
        <p className="note">
          Nobody can sign in here yet. On the server, run <code>lumina set-admin-password</code>, or start LUMINA
          once with <code>LUMINA_ADMIN_PASSWORD</code> set.
        </p>
      ) : (
        <LoginForm go="Open LUMINA Admin" sharedIds={status.data?.shared_ids ?? []}>
          <p className="note">
            Forgot your password? Another LUMINA Admin gives you a new one. If there is none, run{" "}
            <code>lumina set-admin-password</code> on the server.
          </p>
        </LoginForm>
      )}
    </Gate>
  );
}

/** On every page, for whoever still uses the login from the time of one password for everyone. */
function SharedLogin({ loginId }: { loginId: string }) {
  return (
    <div className="banner-old" role="status">
      You use the login <strong>{loginId}</strong>, which has no person's name. On the page{" "}
      <Link to="/admin/people">People</Link>, give each LUMINA Admin an ID of their own, you too. Then sign in with
      yours and remove this one.
    </div>
  );
}

/** On every page of LUMINA Admin, because nobody can sign in after that day. */
function SignInExpires() {
  const settings = useAsync(signInApi.get).data;
  if (!settings || settings.mode !== "on" || !settings.expires_soon) return null;
  const days = settings.expires_in_days ?? 0;
  const what = settings.credential_kind === "certificate" ? "certificate" : "client secret";
  return (
    <div className="banner-old" role="alert">
      The {what} of the company sign-in{" "}
      {days < 0 ? "has expired, so nobody can sign in" : `expires ${days === 0 ? "today" : `in ${count(days, "day")}`}. After that nobody can sign in`}
      . Enter a new one under <Link to="/admin/sign-in">Company sign-in</Link>.
    </div>
  );
}

/** How many projects need someone because of the graphs that come in by themselves. */
function NewGraphs() {
  const { pathname } = useLocation();
  const updates = useAsync(graphApi.updates, [pathname]).data;
  const need = updates?.on ? needsYou(updates.projects) : 0;
  if (!need) return null;
  return (
    <span className="tag warn" title={`${count(need, "project needs", "projects need")} you`}>
      {need}
    </span>
  );
}

export function AdminLayout() {
  const login = useLogin();
  const admin = useIsAdmin();
  const [session, setSession] = useState<AdminSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    setError(null);
    if (!admin) {
      setSession(null);
      return;
    }
    adminApi.session().then(setSession, (e: Error) => {
      const now = getLogin();
      // Someone took the role away. (A sign-in that has ended is forgotten already.)
      if (now && e instanceof ApiError && e.status === 403) setLogin({ ...now, admin: false });
      else setError(e.message);
    });
  }, [admin, login]);

  if (!admin) return <Locked />;
  if (!session) return error ? <p className="error adm-err">{error}</p> : null;

  async function signOut() {
    await loginApi.signOut();
    navigate("/admin");
  }

  return (
    <div className="adm">
      <header className="adm-top">
        <div className="adm-top-in">
          <Link to="/admin" className="adm-brand">
            <Logo size={30} />
            LUMINA <span>Admin</span>
          </Link>
          <div className="adm-top-r">
            <span className="adm-who">
              Signed in as <strong>LUMINA Admin</strong> ({session.actor})
            </span>
            {session.by_password && <button onClick={signOut}>Sign out</button>}
            <Link to="/">Leave Admin</Link>
          </div>
        </div>
      </header>
      <div className="adm-body">
        <nav className="adm-nav" aria-label="Admin">
          <span className="lbl">LUMINA Admin</span>
          <NavLink className="side" to="/admin" end>
            Projects
          </NavLink>
          <NavLink className="side" to="/admin/feedback">
            Root cause feedback
          </NavLink>
          <NavLink className="side" to="/admin/trackers">
            Jira and RTC
          </NavLink>
          <NavLink className="side" to="/admin/graph-updates">
            New code graphs
            <NewGraphs />
          </NavLink>
          <NavLink className="side" to="/admin/models">
            Models and limits
          </NavLink>
          <NavLink className="side" to="/admin/decision-model">
            Decision model
          </NavLink>
          <NavLink className="side" to="/admin/agent-setup">
            Agent setup
          </NavLink>
          <NavLink className="side" to="/admin/scripts">
            Script approvals
          </NavLink>
          <NavLink className="side" to="/admin/sandbox">
            Python sandbox
          </NavLink>
          <NavLink className="side" to="/admin/report-template">
            Report template
          </NavLink>
          <NavLink className="side" to="/admin/people">
            People
          </NavLink>
          <NavLink className="side" to="/admin/mcp-keys">
            MCP keys
          </NavLink>
          <NavLink className="side" to="/admin/storage">
            Storage
          </NavLink>
          <NavLink className="side" to="/admin/audit">
            Audit log
          </NavLink>
          <NavLink className="side" to="/admin/sign-in">
            Company sign-in
          </NavLink>
          <NavLink className="side" to="/admin/password">
            My password
          </NavLink>
          <Release />
        </nav>
        <main className="adm-main">
          <div className="adm-page">
            <SignInExpires />
            {session.shared && session.login_id && <SharedLogin loginId={session.login_id} />}
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
