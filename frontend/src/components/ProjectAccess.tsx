// What a project's pages for its admins have in common (code graph, agent setup, root cause
// feedback): who may open them.

import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { loginApi, ROLE_LABELS, type GraphAccess } from "../api";
import { useCompany, useLogin } from "../identity";
import { Dialog } from "./Dialog";
import { Gate, YourPages } from "./Gate";
import { LoginForm } from "./LoginForm";
import { Logo } from "./Logo";
import { PasswordForm } from "./PasswordForm";

/** The page for someone who may not open it, or hasn't signed in yet. */
export function ProjectGate({
  page,
  title,
  about,
  go,
  roles,
}: {
  page: { project_key: string | null; signed_in_as: string | null; shared_ids: string[] };
  title: string;
  about: string;
  /** The button that signs in. */
  go: string;
  /** Who gets in, e.g. "the project's Project Admins". */
  roles: string;
}) {
  const company = useCompany();
  const login = useLogin();
  const as = company?.name ?? page.signed_in_as;
  return (
    <Gate title={title} about={about} back={{ to: `/projects/${page.project_key}`, text: "Back to the project" }}>
      {as ? (
        <>
          <p>
            You are signed in as <strong>{as}</strong>. This page is for {roles}, and for a LUMINA Admin.
          </p>
          {login && <YourPages login={login} />}
          <p className="note">
            Do you need it? A LUMINA Admin gives you the role on the page{" "}
            <Link to="/admin/people">People</Link>. Then open this page again.
          </p>
          {login && (
            <button className="btn gate-other" onClick={() => void loginApi.signOut()}>
              Sign in with another ID
            </button>
          )}
        </>
      ) : (
        <LoginForm go={go} sharedIds={page.shared_ids}>
          <p className="note">
            This page is for {roles}, and for a LUMINA Admin. No ID, or forgot your password? A LUMINA Admin gives
            you one.
          </p>
        </LoginForm>
      )}
    </Gate>
  );
}

/** The top bar of the page, in LUMINA Admin's look. */
export function ProjectFrame({
  what,
  projectKey,
  access,
  children,
}: {
  what: "Code graph" | "Agent setup" | "Root cause feedback";
  projectKey: string;
  access: Pick<GraphAccess, "role" | "actor" | "by_password"> | null;
  children: ReactNode;
}) {
  const login = useLogin();
  const [changing, setChanging] = useState(false);
  const admin = access?.role === "lumina_admin";
  return (
    <div className="adm">
      <header className="adm-top">
        <div className="adm-top-in">
          {/* A LUMINA Admin comes here from LUMINA Admin, so the logo leads back there. */}
          <Link to={admin ? "/admin" : `/projects/${projectKey}`} className="adm-brand">
            <Logo size={30} />
            LUMINA <span>{what}</span>
          </Link>
          <div className="adm-top-r">
            {access && (
              <span className="adm-who">
                Signed in as{" "}
                <strong>{access.role === "lumina_admin" ? "LUMINA Admin" : ROLE_LABELS[access.role]}</strong> (
                {access.actor})
              </span>
            )}
            {access?.by_password && !admin && (
              <>
                {login && !login.shared && <button onClick={() => setChanging(true)}>Change password</button>}
                <button onClick={() => void loginApi.signOut()}>Sign out</button>
              </>
            )}
            {what !== "Agent setup" && access?.role === "project_admin" && (
              <Link to={`/manage/${projectKey}`}>Agent setup</Link>
            )}
            {what !== "Code graph" && access && <Link to={`/graphs/${projectKey}`}>Code graph</Link>}
            {what !== "Root cause feedback" && access?.role === "project_admin" && (
              <Link to={`/feedback/${projectKey}`}>Root cause feedback</Link>
            )}
            {admin && <Link to="/admin">LUMINA Admin</Link>}
            <Link to={`/projects/${projectKey}`}>Back to the project</Link>
          </div>
        </div>
      </header>
      {children}
      {changing && (
        <Dialog title="Change your password" onClose={() => setChanging(false)}>
          <PasswordForm className="ppl-dlg" />
        </Dialog>
      )}
    </div>
  );
}
