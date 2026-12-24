import { Link } from "react-router-dom";
import { useUserName } from "../identity";
import { Logo } from "./Logo";

/** A project's page for its Graph Manager or Project Admin, for someone who has neither role. Only
 * with company sign-in: people have roles by name then, and no password opens the page. */
export function NoRole({
  projectKey,
  title,
  about,
  roles,
}: {
  projectKey: string;
  title: string;
  about: string;
  /** Who gets in, e.g. "its Project Admin". */
  roles: string;
}) {
  return (
    <div className="adm-login">
      <header>
        <Link to="/" className="adm-brand">
          <Logo size={30} />
          LUMINA
        </Link>
        <Link to={`/projects/${projectKey}`}>Back to the project</Link>
      </header>
      <div className="wrap">
        <section>
          <Logo size={72} />
          <div>
            <h1>{title}</h1>
            <p>{about}</p>
          </div>
          <p>
            You are signed in as <strong>{useUserName()}</strong>. This page is for {roles} and for a LUMINA
            Admin.
          </p>
          <p className="note">
            Do you need it? A LUMINA Admin gives you the role on the page <Link to="/admin/people">People</Link>.
            Then open this page again.
          </p>
        </section>
      </div>
    </div>
  );
}
