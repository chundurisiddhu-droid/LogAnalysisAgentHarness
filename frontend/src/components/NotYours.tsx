import { useEffect } from "react";
import { Link } from "react-router-dom";
import { loginApi, ROLE_LABELS } from "../api";
import { askCompany } from "../companySignIn";
import { useCompany, useLogin, useLuminaAdmins, useMyProjects, useUserName } from "../identity";
import { pageOf, some, whomToAsk } from "../roles";
import { EntranceFrame } from "./EntranceFrame";

/** For someone who is signed in and opened a page that isn't for them: who they are, the way to what they
 * do look after, and whom to ask. */
export function NotYours({ project, admins = false }: { project?: { key: string; name: string }; admins?: boolean }) {
  const name = useUserName();
  const company = useCompany();
  const login = useLogin();
  const mine = useMyProjects();
  const luminaAdmins = useLuminaAdmins();
  const here = mine.find((r) => r.project_key === project?.key && r.role === "graph_manager");
  const others = mine.filter((r) => r.project_key !== project?.key).map((r) => r.project_name);

  // Someone may have given them the role since this browser asked.
  useEffect(() => void askCompany(), []);

  const title = admins
    ? "This page is for LUMINA Admins"
    : here
      ? `This page is for the Project Admins of ${project?.name}`
      : `You don't look after ${project?.name}`;
  const does = here ? `you are its ${ROLE_LABELS[here.role]}` : others.length ? `you look after ${some(others)}` : "";
  return (
    <EntranceFrame title={title}>
      <p>
        {!admins && !here && "This page is for the people who do. "}You are signed in as <strong>{name}</strong>
        {does && `, and ${does}`}.
      </p>
      {here ? (
        <Link className="btn-red btn-wide" to={pageOf(here.project_key, here.role)}>
          Open its code graph
        </Link>
      ) : mine.length === 0 ? (
        <Link className="btn-red btn-wide" to="/">
          Go to the dashboard
        </Link>
      ) : (
        <div className="en-mine">
          {mine.map((r) => (
            <Link key={r.project_key} className={mine.length === 1 ? "btn-red btn-wide" : "ebtn"} to={pageOf(r.project_key, r.role)}>
              Manage {r.project_name}
            </Link>
          ))}
        </div>
      )}
      <div className="en-help">
        {project && <Link to={`/projects/${project.key}`}>See the investigations of {project.name}</Link>}
        <p>Do you need this page? Ask {whomToAsk(luminaAdmins)}, who gives you the role.</p>
        {login && !company?.name && (
          <button type="button" className="elk" onClick={() => void loginApi.signOut()}>
            Log in with another ID
          </button>
        )}
      </div>
    </EntranceFrame>
  );
}
