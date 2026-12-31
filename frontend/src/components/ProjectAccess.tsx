// What the pages for whoever looks after a project have in common: who may open them, and their menu.

import { useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAccess } from "../access";
import { loginApi, ROLE_LABELS, type GraphAccess } from "../api";
import { ROLE_GUIDES } from "../guides/roles";
import { useCompany, useLogin } from "../identity";
import { AdminShell, MenuLink } from "./AdminShell";
import { Dialog } from "./Dialog";
import { Gate, YourPages } from "./Gate";
import { LoginForm } from "./LoginForm";
import { PasswordForm } from "./PasswordForm";
import { Tabs } from "./Tabs";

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

const pageOf = (key: string, role: GraphAccess["role"]) => `/${role === "graph_manager" ? "graphs" : "manage"}/${key}`;

/** The pages of whoever looks after a project, in LUMINA Admin's look: the menu has their projects. */
export function ProjectFrame({
  projectKey,
  name,
  access,
  error,
  people = false,
  children,
}: {
  projectKey: string;
  /** Of the project, once it is known. */
  name?: string;
  access: Pick<GraphAccess, "role" | "actor" | "by_password"> | null;
  error: string | null;
  /** This is the page People: the menu leads to it in the other projects too. */
  people?: boolean;
  children: ReactNode;
}) {
  const { state } = useAccess();
  const login = useLogin();
  const { pathname } = useLocation();
  const [changing, setChanging] = useState(false);
  if (!access) return error ? <p className="error adm-err">{error}</p> : null;

  // Someone with a company account can have other projects too. LUMINA tells about them only while
  // project access is on, and then only about those whose requests they answer (F-56).
  const decides = state?.decides ?? [];
  const waiting = (key: string) => decides.find((d) => d.key === key)?.waiting ?? 0;
  const projects = [
    ...(login?.roles ?? []),
    ...decides.map((d) => ({ project_key: d.key, project_name: d.name, role: "project_admin" as const })),
  ];
  if (!projects.some((p) => p.project_key === projectKey) && access.role !== "lumina_admin")
    projects.push({ project_key: projectKey, project_name: name ?? projectKey, role: access.role });
  return (
    <AdminShell
      home={`/projects/${projectKey}`}
      title="Projects"
      who={access.actor}
      role={access.role === "lumina_admin" ? "LUMINA Admin" : ROLE_LABELS[access.role]}
      byPassword={access.by_password}
      password={
        access.by_password &&
        login &&
        !login.shared && (
          <button className="lk" onClick={() => setChanging(true)}>
            My password
          </button>
        )
      }
      back={{ to: `/projects/${projectKey}`, text: "Back to LUMINA" }}
      menu={
        <>
          <span className="adm-lbl">{projects.length === 1 ? "Your project" : "Your projects"}</span>
          {projects.map((p) => (
            <MenuLink
              key={p.project_key}
              to={people && p.role === "project_admin" ? `/people/${p.project_key}` : pageOf(p.project_key, p.role)}
              on={p.project_key === projectKey}
              badge={waiting(p.project_key)}
            >
              {p.project_name}
            </MenuLink>
          ))}
        </>
      }
    >
      <div className="adm-head">
        <div className="pr-title">
          <h1>{name}</h1>
          <span className="mono">{projectKey}</span>
        </div>
      </div>
      <Tabs
        label="Parts of the project"
        tabs={[
          ...(access.role === "graph_manager" ? [] : [{ to: `/manage/${projectKey}`, name: "Skills and instructions" }]),
          { to: `/graphs/${projectKey}`, name: "Code graph", end: true },
          ...(access.role === "graph_manager" ? [] : [{ to: `/feedback/${projectKey}`, name: "Root cause feedback" }]),
          ...(decides.some((d) => d.key === projectKey)
            ? [{ to: `/people/${projectKey}`, name: "People", count: waiting(projectKey) }]
            : []),
          // A Project Admin can read both guides: the tab stays with the one that is open.
          {
            to:
              access.role === "graph_manager" || pathname === ROLE_GUIDES.graph.at(projectKey)
                ? ROLE_GUIDES.graph.at(projectKey)
                : ROLE_GUIDES.project.at(projectKey),
            name: "Guide",
          },
        ]}
      />
      {error && <div className="error">{error}</div>}
      {children}
      {changing && (
        <Dialog title="Change your password" onClose={() => setChanging(false)}>
          <PasswordForm className="ppl-dlg" />
        </Dialog>
      )}
    </AdminShell>
  );
}
