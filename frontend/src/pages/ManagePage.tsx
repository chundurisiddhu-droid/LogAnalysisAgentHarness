// A project's agent setup page (phase 6): its Project Admin, or the LUMINA Admin, edits the
// project's instructions, skills, sub-agents, scripts and reference docs, publishes a
// version, rolls back, and tries a version on a past investigation.

import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { graphSignIn, setupApi, type SetupAccess, type SetupPage } from "../api";
import { AgentSetup } from "../components/AgentSetup";
import { Logo } from "../components/Logo";
import { NoRole } from "../components/NoRole";
import { useAdminToken, useCompany, useGraphToken, useUserName } from "../identity";

function Frame({
  projectKey,
  access,
  onSignOut,
  children,
}: {
  projectKey: string;
  access: SetupAccess | null;
  onSignOut?: () => void;
  children: ReactNode;
}) {
  return (
    <div className="adm">
      <header className="adm-top">
        <div className="adm-top-in">
          {/* The LUMINA Admin comes here from LUMINA Admin, so the logo leads back there. */}
          <Link
            to={access?.role === "lumina_admin" ? "/admin" : `/projects/${projectKey}`}
            className="adm-brand"
          >
            <Logo size={30} />
            LUMINA <span>Agent setup</span>
          </Link>
          <div className="adm-top-r">
            {access && (
              <span>
                Signed in as{" "}
                <strong>{access.role === "lumina_admin" ? "LUMINA Admin" : "Project Admin"}</strong> (
                {access.actor})
              </span>
            )}
            {access?.by_password && access.role === "project_admin" && onSignOut && (
              <button onClick={onSignOut}>Sign out</button>
            )}
            {access && <Link to={`/graphs/${projectKey}`}>Code graph</Link>}
            {access?.role === "lumina_admin" && <Link to="/admin">LUMINA Admin</Link>}
            <Link to={`/projects/${projectKey}`}>Back to the project</Link>
          </div>
        </div>
      </header>
      {children}
    </div>
  );
}

function SignIn({ page, onDone }: { page: SetupPage; onDone: () => void }) {
  const name = useUserName();
  const key = page.project_key ?? "";
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await setupApi.signIn(key, password);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="adm-login">
      <header>
        <Link to="/" className="adm-brand">
          <Logo size={30} />
          LUMINA
        </Link>
        <Link to={`/projects/${key}`}>Back to the project</Link>
      </header>
      <div className="wrap">
        <form onSubmit={submit}>
          <Logo size={72} />
          <div>
            <h1>Agent setup of {page.project_name}</h1>
            <p>What the agent knows about this project: instructions, skills, sub-agents, scripts and docs.</p>
          </div>
          {page.password_set ? (
            <>
              <label className="field">
                Project Admin password
                <input
                  type="password"
                  autoFocus
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                />
              </label>
              {error && <div className="error">{error}</div>}
              <button className="go" type="submit" disabled={!password || busy}>
                Open the agent setup
              </button>
              <p className="note">
                You sign in as <strong>{name}</strong>; changes and versions are recorded under that
                name. This sign-in also opens the project's{" "}
                <Link to={`/graphs/${key}`}>code graph page</Link>. Python scripts you add run only
                after the LUMINA Admin approves them.
              </p>
            </>
          ) : (
            <p className="note">
              This project has no Project Admin password yet. The LUMINA Admin sets one in LUMINA
              Admin, under Projects, then {page.project_name}.
            </p>
          )}
          <p className="note">
            LUMINA Admin? <Link to="/admin">Sign in to LUMINA Admin</Link>, then open this page
            again.
          </p>
        </form>
      </div>
    </div>
  );
}

/** /manage/:key */
export function ManagePage() {
  const { key = "" } = useParams();
  const adminToken = useAdminToken();
  const company = useCompany();
  const token = useGraphToken(key);
  const [page, setPage] = useState<SetupPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setupApi.page(key).then(
      (p) => {
        // A sign-in the server no longer knows (expired, or the password changed): forget it.
        const who = graphSignIn(key);
        if (!p.access && who.token) who.forget();
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [key]);

  useEffect(() => {
    load();
  }, [load, adminToken, token]);

  async function signOut() {
    await setupApi.signOut(key);
    load();
  }

  if (!page)
    return (
      <Frame projectKey={key} access={null}>
        <main className="ms-main">{error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}</main>
      </Frame>
    );
  if (!page.access && company?.name) {
    return (
      <NoRole
        projectKey={key}
        title={`Agent setup of ${page.project_name}`}
        about="What the agent knows about this project: instructions, skills, sub-agents, scripts and docs."
        roles="the project's Project Admin"
      />
    );
  }
  if (!page.access) return <SignIn page={page} onDone={load} />;
  return (
    <Frame projectKey={key} access={page.access} onSignOut={signOut}>
      <main className="ms-main">
        <div className="as-page-h">
          <h1>Agent setup of {page.project_name}</h1>
          <p>
            Every investigation in {page.project_name} gets this on top of the global setup.
            {page.access.role === "project_admin" &&
              " Python scripts wait for the LUMINA Admin's approval before they run."}
          </p>
        </div>
        <AgentSetup scope={key} page={page} setPage={setPage} reload={load} />
      </main>
    </Frame>
  );
}
