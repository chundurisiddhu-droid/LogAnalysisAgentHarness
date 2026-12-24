import { useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { adminApi, api, signInApi, type AdminSession } from "../../api";
import { Logo } from "../../components/Logo";
import { count } from "../../format";
import { setAdminToken, useAdminToken } from "../../identity";
import { useAsync } from "../../useAsync";

/** Password page for LUMINA Admin (F-33). */
function PasswordPage() {
  const status = useAsync(adminApi.status);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const s = await adminApi.signIn(password);
      setAdminToken(s.token ?? null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="adm-login">
      <header>
        <Link to="/admin" className="adm-brand">
          <Logo size={30} />
          LUMINA
        </Link>
        <Link to="/">Back to the dashboard</Link>
      </header>
      <div className="wrap">
        <form onSubmit={submit}>
          <Logo size={72} />
          <div>
            <h1>LUMINA Admin</h1>
            <p>Projects, models and limits, the agent setup, and the audit log</p>
          </div>
          {status.data && !status.data.password_set ? (
            <p className="note">
              No admin password is set yet. On the server, run{" "}
              <code>lumina set-admin-password</code>, or start LUMINA once with{" "}
              <code>LUMINA_ADMIN_PASSWORD</code> set.
            </p>
          ) : (
            <>
              <label className="field">
                Password
                <input
                  type="password"
                  autoFocus
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Admin password"
                  autoComplete="current-password"
                />
              </label>
              {error && <div className="error">{error}</div>}
              <button className="go" type="submit" disabled={!password || busy}>
                Open LUMINA Admin
              </button>
              <p className="note">
                Full access: projects, models and limits, code graphs, agent setups, script
                approvals and the audit log. A project's Graph Manager signs in on that project's
                code graph page instead, and its Project Admin on its agent setup page.
              </p>
            </>
          )}
        </form>
      </div>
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

export function AdminLayout() {
  const token = useAdminToken();
  const [session, setSession] = useState<AdminSession | null>(null);
  const health = useAsync(api.health);
  const navigate = useNavigate();

  useEffect(() => {
    if (!token) {
      setSession(null);
      return;
    }
    adminApi.session().then(setSession, () => setAdminToken(null));
  }, [token]);

  if (!token) return <PasswordPage />;
  if (!session) return null;

  async function signOut() {
    await adminApi.signOut().catch(() => undefined);
    setAdminToken(null);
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
            <span>
              Signed in as <strong>LUMINA Admin</strong> ({session.actor})
            </span>
            <button onClick={signOut}>Sign out</button>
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
            Admin password
          </NavLink>
          {health.data && (
            <span className="muted" style={{ fontSize: 12, padding: "14px 10px" }}>
              LUMINA release {health.data.version}
            </span>
          )}
        </nav>
        <main className="adm-main">
          <div className="adm-page">
            <SignInExpires />
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
